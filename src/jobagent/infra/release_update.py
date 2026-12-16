"""Signed release policy check and safe updates for official managed installs."""

from __future__ import annotations

import json
import os
import ssl
import subprocess
import sys
import time
import tomllib
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable

from jobagent import __version__
from jobagent.infra.cloud_client import PROTOCOL_VERSION
from jobagent.infra.tls_support import verified_context
from jobagent.infra.protocol import RELEASE_SIGNING_PUBLIC_KEY, ProtocolError, verify_signed_payload
from jobagent.infra.state import (
    load_json,
    release_cache_path,
    save_json,
    update_lock_path,
)

DEFAULT_CORE_API_BASE = "https://api.agentmesh360.com"
OFFICIAL_REPO_URLS = {
    "https://github.com/jiyangnan/AgentMesh-JobAgent.git",
    "git@github.com:jiyangnan/AgentMesh-JobAgent.git",
}
CACHE_TTL_SECONDS = 5 * 60
UpdateEventHandler = Callable[..., None]
POSIX_INSTALL_COMMAND = (
    "bash -c 'set -euo pipefail; installer=\"$(mktemp)\"; "
    "trap \"rm -f \\\"$installer\\\"\" EXIT; "
    "if ! curl -fL --retry 3 --connect-timeout 15 -o \"$installer\" "
    "https://github.com/jiyangnan/AgentMesh-JobAgent/releases/latest/download/install.sh; "
    "then curl -fL --retry 3 --connect-timeout 15 -o \"$installer\" "
    "https://raw.githubusercontent.com/jiyangnan/AgentMesh-JobAgent/main/scripts/install.sh; "
    "fi; bash \"$installer\"'"
)
WINDOWS_INSTALL_COMMAND = (
    "$ErrorActionPreference = 'Stop'; "
    "$installer = Join-Path ([IO.Path]::GetTempPath()) "
    "('jobagent-install-' + [guid]::NewGuid() + '.ps1'); "
    "try { try { Invoke-WebRequest -UseBasicParsing -Uri "
    "'https://github.com/jiyangnan/AgentMesh-JobAgent/releases/latest/download/install.ps1' "
    "-OutFile $installer } catch { Invoke-WebRequest -UseBasicParsing -Uri "
    "'https://raw.githubusercontent.com/jiyangnan/AgentMesh-JobAgent/main/scripts/install.ps1' "
    "-OutFile $installer }; & $installer; if ($LASTEXITCODE -ne 0) "
    "{ exit $LASTEXITCODE } } finally { Remove-Item -LiteralPath $installer "
    "-Force -ErrorAction SilentlyContinue }"
)


class UpdateError(RuntimeError):
    pass


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _update_lock_pid(path: Path) -> int:
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except (OSError, TypeError, ValueError):
        return 0


def _version(value: str) -> tuple[int, int, int]:
    try:
        parts = value.split(".")
        if len(parts) != 3:
            raise ValueError
        return tuple(int(part) for part in parts)  # type: ignore[return-value]
    except (TypeError, ValueError) as exc:
        raise UpdateError(f"invalid semantic version: {value}") from exc


def _core_base() -> str:
    return os.environ.get("JOBAGENT_CORE_API_BASE", DEFAULT_CORE_API_BASE).rstrip("/")


def fetch_release_manifest(*, force: bool = False) -> dict[str, Any] | None:
    cache = load_json(release_cache_path()) or {}
    cached_manifest = cache.get("manifest") if isinstance(cache.get("manifest"), dict) else None
    if not force and cached_manifest and time.time() - float(cache.get("fetched_at", 0)) < CACHE_TTL_SECONDS:
        return cached_manifest
    request = urllib.request.Request(
        _core_base() + "/v1/products/jobagent/client-release",
        headers={"Accept": "application/json", "User-Agent": f"jobagent/{__version__}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10, context=verified_context()) as response:
            manifest = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, ssl.SSLError, TimeoutError, json.JSONDecodeError):
        return cached_manifest
    if not isinstance(manifest, dict):
        return cached_manifest
    verify_release_manifest(manifest)
    save_json(release_cache_path(), {"fetched_at": time.time(), "manifest": manifest})
    return manifest


def verify_release_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    signed = verify_signed_payload(manifest, public_key=RELEASE_SIGNING_PUBLIC_KEY)
    if signed.get("product") != "jobagent" or signed.get("channel") != "stable":
        raise ProtocolError("release manifest product/channel mismatch")
    if signed.get("protocol_version") != PROTOCOL_VERSION:
        raise ProtocolError("release manifest protocol version mismatch")
    _version(str(signed.get("latest_client_version", "")))
    _version(str(signed.get("minimum_supported_version", "")))
    commit = str(signed.get("git_commit", ""))
    digest = str(signed.get("artifact_sha256", ""))
    if len(commit) != 40 or len(digest) != 64:
        raise ProtocolError("release manifest commit or artifact digest is invalid")
    return signed


def _package_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _install_metadata(root: Path) -> dict[str, Any] | None:
    override = os.environ.get("JOBAGENT_INSTALL_METADATA")
    path = Path(override).expanduser() if override else root / ".jobagent-install.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) and payload.get("managed") is True else None


def previous_managed_version(root: Path | None = None) -> str | None:
    """Read the pre-update version from the managed checkout reflog, if available."""
    root = root or _package_root()
    if _install_metadata(root) is None:
        return None
    try:
        previous_commit = _run(root, "git", "rev-parse", "HEAD@{1}")
        current_commit = _run(root, "git", "rev-parse", "HEAD")
        if previous_commit == current_commit:
            return None
        pyproject = _run(root, "git", "show", f"{previous_commit}:pyproject.toml")
        value = str(tomllib.loads(pyproject).get("project", {}).get("version", ""))
        _version(value)
    except (
        AttributeError,
        OSError,
        TypeError,
        ValueError,
        UpdateError,
        tomllib.TOMLDecodeError,
    ):
        return None
    return value


def _run(root: Path, *args: str) -> str:
    result = subprocess.run(
        list(args),
        cwd=root,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if result.returncode:
        raise UpdateError(result.stderr.strip() or "command failed: " + " ".join(args))
    return result.stdout.strip()


@contextmanager
def _update_lock():
    path = update_lock_path()
    while True:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            break
        except FileExistsError as exc:
            if _pid_alive(_update_lock_pid(path)):
                raise UpdateError("another Job Agent update is already running") from exc
            try:
                path.unlink()
            except FileNotFoundError:
                pass
    try:
        try:
            os.write(fd, str(os.getpid()).encode("ascii"))
        finally:
            os.close(fd)
        yield
    finally:
        path.unlink(missing_ok=True)


def _archive_sha256(root: Path, commit: str) -> str:
    import hashlib

    env = os.environ.copy()
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_ATTR_NOSYSTEM"] = "1"
    env["GIT_NO_REPLACE_OBJECTS"] = "1"
    result = subprocess.run(
        [
            "git",
            "-c",
            "tar.umask=002",
            "-c",
            f"core.attributesFile={os.devnull}",
            "archive",
            "--format=tar",
            commit,
        ],
        cwd=root,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if result.returncode:
        raise UpdateError(result.stderr.decode("utf-8", errors="replace"))
    return hashlib.sha256(result.stdout).hexdigest()


def apply_managed_update(manifest: dict[str, Any], root: Path | None = None) -> str:
    root = root or _package_root()
    metadata = _install_metadata(root)
    if metadata is None:
        raise UpdateError("source checkout is not an official managed install")
    from jobagent.infra.activity import activity_lock_active

    if activity_lock_active():
        raise UpdateError("a Job Agent action is active; update deferred")
    with _update_lock():
        origin = _run(root, "git", "remote", "get-url", "origin")
        if origin not in OFFICIAL_REPO_URLS:
            raise UpdateError("managed install origin is not the official repository")
        if _run(root, "git", "status", "--porcelain"):
            raise UpdateError("managed install has local changes; update refused")
        old_commit = _run(root, "git", "rev-parse", "HEAD")
        tag = str(manifest["git_tag"])
        commit = str(manifest["git_commit"])
        _run(root, "git", "fetch", "--tags", "origin", tag)
        if _run(root, "git", "rev-parse", f"{tag}^{{commit}}") != commit:
            raise UpdateError("release tag does not resolve to the signed commit")
        if _archive_sha256(root, commit) != manifest["artifact_sha256"]:
            raise UpdateError("release artifact hash mismatch")
        try:
            _run(root, "git", "checkout", "--detach", commit)
            python = Path(sys.executable)
            _run(root, str(python), "-m", "pip", "install", "-e", str(root), "--quiet")
            smoke = _run(root, str(python), "-m", "jobagent", "--version")
            if manifest["latest_client_version"] not in smoke:
                raise UpdateError("updated CLI smoke check returned the wrong version")
        except Exception:
            _run(root, "git", "checkout", "--detach", old_commit)
            _run(root, str(sys.executable), "-m", "pip", "install", "-e", str(root), "--quiet")
            raise
    return str(manifest["latest_client_version"])


def check_for_update(
    *,
    auto_apply: bool = True,
    force: bool = False,
    on_event: UpdateEventHandler | None = None,
) -> dict[str, Any]:
    manifest = fetch_release_manifest(force=force)
    if manifest is None:
        return {"status": "unavailable", "current_version": __version__}
    latest = str(manifest["latest_client_version"])
    minimum = str(manifest["minimum_supported_version"])
    if _version(__version__) >= _version(latest):
        return {"status": "current", "current_version": __version__, "manifest": manifest}
    root = _package_root()
    managed = _install_metadata(root) is not None
    required = _version(__version__) < _version(minimum)
    event_details = {
        "from_version": __version__,
        "to_version": latest,
        "automatic": bool(managed and auto_apply),
        "required": required,
        "notes_url": manifest.get("notes_url"),
    }
    if on_event is not None:
        on_event(
            "client_update_detected",
            message="A signed Job Agent update is available.",
            **event_details,
        )
    if not managed or not auto_apply:
        return {
            "status": "update_required" if required else "update_available",
            "current_version": __version__,
            "latest_version": latest,
            "managed": managed,
            "notes_url": manifest.get("notes_url"),
        }
    if on_event is not None:
        on_event(
            "client_update_started",
            message="Job Agent is updating before the requested command.",
            **event_details,
        )
    try:
        version = apply_managed_update(manifest, root=root)
    except Exception as exc:
        if on_event is not None:
            recovery: dict[str, Any] = {
                "error_code": "client_update_failed",
                "next_suggested": (
                    "Resolve the reported update error, then run the same command again."
                ),
            }
            if str(exc) == "release artifact hash mismatch":
                recovery = {
                    "error_code": "release_artifact_hash_mismatch",
                    "next_suggested": (
                        "Re-run the official installer once, then repeat the original command. "
                        "The installer preserves Job Agent account state and browser sessions."
                    ),
                    "recovery_commands": {
                        "macos_linux": POSIX_INSTALL_COMMAND,
                        "windows_powershell": WINDOWS_INSTALL_COMMAND,
                    },
                }
            on_event(
                "client_update_failed",
                message=str(exc),
                **recovery,
                **event_details,
            )
        raise
    if on_event is not None:
        on_event(
            "client_update_completed",
            message="Job Agent updated successfully.",
            **event_details,
        )
    return {"status": "updated", "from_version": __version__, "to_version": version}


def maybe_auto_update(*, on_event: UpdateEventHandler | None = None) -> dict[str, Any]:
    return check_for_update(auto_apply=True, on_event=on_event)
