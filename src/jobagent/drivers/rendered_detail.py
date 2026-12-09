"""Explicit, bounded 51JOB DOM reading on an already-bound account tab."""
from __future__ import annotations

import re
import time
from urllib.parse import urlsplit

from jobagent.platforms.discovery import CollectionError

SNAPSHOT = r"""(() => {
  const start_url = location.href, text = document.body?.innerText || '';
  const nodes = [...document.querySelectorAll('.job_msg')];
  const node = nodes.length === 1 ? nodes[0] : null;
  const jd = node?.innerText?.trim() || '';
  const visible = !!node?.getClientRects().length;
  const shell = visible && jd ? text.replace(jd, '') : text;
  const verificationFrame = [...document.querySelectorAll('iframe')].some(frame =>
    /captcha|verify|geetest/i.test(frame.src) && frame.getClientRects().length > 0);
  const platform_challenge = nodes.length === 0 && [...document.querySelectorAll('meta[name]')]
    .some(meta => ['aliyun_waf_aa','aliyun_waf_oo','aliyun_waf_00'].includes(meta.getAttribute('name')));
  return {start_url,url:location.href,ready:document.readyState,
    platform_challenge,
    restricted:verificationFrame || /安全验证|滑动验证|访问过于频繁|访问受限|请完成验证/.test(shell),
    login:/登录后查看|请先登录|登录后继续/.test(shell),
    count:nodes.length,visible,
    too_large:jd.length>20000,jd:jd.length>20000?'':jd};
})()"""


def _stop(code, *, retryable=False, user_action=False, diagnostic=None):
    prompt = "请在当前专用浏览器完成登录或验证，然后恢复原任务。" if user_action else ""
    if code == "detail_platform_challenge":
        prompt = "检测到平台校验，已停止读取。请检查当前专用浏览器，不会自动重试。"
    raise CollectionError(code, "Read-only detail collection stopped; the original request is preserved",
        user_prompt=prompt,
        details={"retryable": retryable, "request_preserved": True,
                 **({"diagnostic": diagnostic} if diagnostic is not None else {}),
                 **({"requires_user_action": True} if user_action else {})})


def _official(url):
    try:
        parsed = urlsplit(url)
        return (parsed.scheme == "https" and parsed.port in {None, 443} and not parsed.username
                and not parsed.password and (parsed.hostname == "51job.com"
                or (parsed.hostname or "").endswith(".51job.com")))
    except (TypeError, ValueError):
        return False


def read_rendered_51job(cdp, url):
    """No reconnect, new target, click, fetch fallback or recruiting action."""
    from jobagent.platforms.detail_reader import detail_url_allowed
    expected = urlsplit(url)
    if not detail_url_allowed("51job", url) or expected.hostname != "jobs.51job.com":
        _stop("detail_rendered_unsupported")
    started = time.monotonic()
    deadline = started + 30

    def transport_failure(stage, exception_type):
        # Fixed categories only: never return exception text, URLs or page data.
        _stop("detail_transport_failed", retryable=True, diagnostic={
            "stage": stage, "exception_type": exception_type,
            "elapsed_ms": min(30000, max(0, int((time.monotonic()-started)*1000)))})

    if not cdp.connected:
        transport_failure("connection_check", "not_connected")

    def remaining():
        budget = deadline - time.monotonic()
        if budget <= 0:
            _stop("detail_navigation_timeout", retryable=True)
        return min(5, budget)

    def snapshot(stage):
        try:
            response = cdp.evaluate(SNAPSHOT, timeout=remaining(), strict_deadline=True)
        except (RuntimeError, OSError) as exc:
            transport_failure(stage, "OSError" if isinstance(exc, OSError) else "RuntimeError")
        remaining()
        value = response.get("result", {}).get("value") if isinstance(response, dict) else None
        if not isinstance(value, dict) or value.get("error") or value.get("ok") is False:
            _stop("detail_read_failed", retryable=True)
        for location in (value.get("start_url"), value.get("url")):
            if not isinstance(location, str) or not _official(location):
                _stop("detail_identity_mismatch")
            if re.search(r"/(?:user|login|verify|captcha)(?:/|$|[._-])", urlsplit(location).path, re.IGNORECASE):
                _stop("detail_user_action_required", user_action=True)
        if value.get("platform_challenge") is True and value.get("count") == 0:
            _stop("detail_platform_challenge", user_action=True)
        return value

    # Search titles and the previous JD are not evidence of a verification wall.
    source_url = snapshot("pre_navigation_snapshot")["url"]
    try:
        navigation = cdp.send("Page.navigate", {"url": url}, timeout=remaining(), strict_deadline=True)
    except (RuntimeError, OSError) as exc:
        transport_failure("navigation", "OSError" if isinstance(exc, OSError) else "RuntimeError")
    if not isinstance(navigation, dict) or navigation.get("errorText") or navigation.get("error"):
        _stop("detail_navigation_failed", retryable=True)
    arrived = False
    while True:
        value = snapshot("post_navigation_snapshot")
        locations = [urlsplit(location) for location in (value["start_url"], value["url"])]
        on_target = all((actual.hostname, actual.path) == (expected.hostname, expected.path) for actual in locations)
        if not on_target:
            if arrived or value["start_url"] != source_url or value["url"] != source_url:
                _stop("detail_identity_mismatch")
            # Page.navigate may acknowledge before the old document is replaced.
            if deadline-time.monotonic() <= 0.25:
                _stop("detail_navigation_timeout", retryable=True)
            time.sleep(min(0.25, remaining()))
            continue
        arrived = True
        if value.get("restricted") or value.get("login"):
            _stop("detail_user_action_required", user_action=True)
        if type(value.get("count")) is not int or value["count"] < 0:
            _stop("detail_read_failed", retryable=True)
        if value["count"] > 1:
            _stop("detail_description_ambiguous")
        if value.get("too_large"):
            _stop("detail_content_too_large")
        if value.get("ready") == "complete" and value["count"] == 1 and value.get("visible"):
            jd = value.get("jd")
            if not isinstance(jd, str):
                _stop("detail_read_failed", retryable=True)
            if len(jd) > 20000:
                _stop("detail_content_too_large")
            if jd.strip():
                return {"url": value["url"], "jd": jd.strip()}
        if deadline-time.monotonic() <= 0.25:
            _stop("detail_description_missing" if value.get("ready") == "complete" else "detail_navigation_timeout",
                  retryable=value.get("ready") != "complete")
        time.sleep(min(0.25, remaining()))
