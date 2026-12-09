"""Boss collection flow.

The flow is platform-specific because endpoint shape, pagination, login
degradation, and response parsing are all Boss concerns. It depends on the
browser driver runtime but does not belong inside the driver package.
"""

from __future__ import annotations

import json
import time
from typing import Any, NoReturn
from urllib.parse import quote

from jobagent.domain.models import Job
from jobagent.drivers.boss import create_driver
from jobagent.drivers.boss.base import BossActionDriver
from jobagent.infra.exceptions import (
    LoginRequiredError,
    PlatformEnvironmentRejectedError,
    UserActionRequiredError,
)

from .parser import boss_job_id, parse_boss_job
from .selectors import build_boss_snapshot_script


class BossDataDriver:
    """Fetch Boss listings through the authenticated browser API session."""

    API_URL = "https://www.zhipin.com/wapi/zpgeek/search/joblist.json"
    SEARCH_URL = "https://www.zhipin.com/web/geek/jobs"
    MIN_VISIBLE_PAGE_WAIT_SECONDS = 45

    def __init__(
        self,
        driver: BossActionDriver | None = None,
        *,
        visible_page_wait_seconds: int | float | None = None,
    ):
        self.driver = driver or create_driver()
        self._seen_ids: set[str] = set()
        requested_wait = float(visible_page_wait_seconds or 0)
        self.visible_page_wait_seconds = max(
            float(self.MIN_VISIBLE_PAGE_WAIT_SECONDS),
            requested_wait,
        )

    def _fetch_page(
        self,
        query: str,
        city_code: str,
        page: int = 1,
        page_size: int = 15,
    ) -> dict[str, Any]:
        """Fetch one page, using visible results only for a code 37 rejection."""
        url = (
            f"{self.API_URL}?scene=1&query={quote(query)}"
            f"&city={quote(city_code)}&page={max(1, int(page))}"
            f"&pageSize={max(1, min(100, int(page_size)))}"
        )
        api_fetch = getattr(self.driver, "api_fetch", None)
        if not callable(api_fetch):
            raise RuntimeError("Boss Discover requires the CDP browser driver")
        try:
            result = api_fetch(url)
        except RuntimeError:
            if getattr(self.driver, "bulk_readonly", False):
                raise  # A bulk read must not silently turn into foreground navigation.
            # A dedicated Chrome may render Boss successfully while an
            # in-page fetch is temporarily unavailable. Reuse the visible
            # search flow instead of classifying that transport failure as a
            # platform rejection.
            return self._fetch_visible_page(query, city_code, page, page_size)
        if not isinstance(result, dict):
            raise RuntimeError("Boss job search API returned an unexpected payload")

        code = result.get("code")
        message = str(result.get("message") or result.get("zpMessage") or "")
        message_lower = message.lower()
        if code != 0 and any(marker in message_lower for marker in ("登录", "login")):
            raise LoginRequiredError()
        if code != 0 and any(
            marker in message_lower
            for marker in ("安全验证", "请完成验证", "拖动滑块", "验证码", "verify")
        ):
            raise UserActionRequiredError(
                "verification_required",
                "Boss requires a visible security verification before Discover can continue",
                "请在已经打开的 Boss 直聘页面完成安全验证，完成后回复我“已完成验证”。",
            )
        if code == 37 and any(
            marker in message_lower for marker in ("环境存在异常", "环境异常", "abnormal environment")
        ):
            if getattr(self.driver, "bulk_readonly", False):
                raise PlatformEnvironmentRejectedError("boss",
                    "Boss rejected the read-only request; preserve the session and task", upstream_code=code)
            return self._fetch_visible_page(
                query, city_code, page, page_size, rejection_observed=True,
            )
        if code != 0:
            raise RuntimeError(
                f"Boss job search API failed with code {code}: "
                f"{message or 'unknown error'}"
            )
        return result

    def _fetch_visible_page(
        self,
        query: str,
        city_code: str,
        page: int,
        page_size: int,
        *,
        rejection_observed: bool = False,
    ) -> dict[str, Any]:
        """Read a rendered page, retaining any actual upstream rejection evidence."""
        snapshot_page = getattr(self.driver, "snapshot_search_page", None)
        open_page = getattr(self.driver, "open_url_in_new_tab", None)
        execute = getattr(self.driver, "_exec_js", None)
        if not callable(snapshot_page) and (not callable(open_page) or not callable(execute)):
            self._visible_read_failed(
                "visible-page recovery is unavailable", rejection_observed,
            )
        url = (
            f"{self.SEARCH_URL}?query={quote(query)}"
            f"&city={quote(city_code)}&page={max(1, int(page))}"
        )
        script = build_boss_snapshot_script(limit=page_size)
        if callable(snapshot_page):
            result = snapshot_page(
                url,
                script,
                wait_seconds=self.visible_page_wait_seconds,
                timeout=8,
            )
        else:
            opened = open_page(url, wait_seconds=10)
            if not isinstance(opened, dict) or not opened.get("ok"):
                if isinstance(opened, dict) and opened.get("error") == "verification_required":
                    raise UserActionRequiredError(
                        "verification_required",
                        "Boss requires a visible security verification before Discover can continue",
                        "请在已经打开的 Boss 直聘页面完成安全验证，完成后回复我“已完成验证”。",
                    )
                self._visible_read_failed(
                    str(opened.get("error") or "search page could not be opened")
                    if isinstance(opened, dict) else "unexpected page-open result",
                    rejection_observed or bool(
                        isinstance(opened, dict) and opened.get("environmentRejected")
                    ),
                )
            result = execute(script, timeout=8)
        snapshot: dict[str, Any]
        if isinstance(result, dict) and "raw" in result:
            try:
                parsed = json.loads(str(result["raw"]))
                snapshot = parsed if isinstance(parsed, dict) else {}
            except (json.JSONDecodeError, TypeError):
                snapshot = {}
        else:
            snapshot = result if isinstance(result, dict) else {}
        if snapshot.get("loginRequired"):
            raise LoginRequiredError()
        if snapshot.get("verificationRequired"):
            raise UserActionRequiredError(
                "verification_required",
                "Boss requires a visible security verification before Discover can continue",
                "请在已经打开的 Boss 直聘页面完成安全验证，完成后回复我“已完成验证”。",
            )
        if snapshot.get("environmentRejected"):
            raise PlatformEnvironmentRejectedError(
                "boss",
                "Boss visibly reported that the current browser environment is unavailable",
                upstream_code=37,
            )
        cards = snapshot.get("cards")
        if isinstance(cards, list) and (cards or snapshot.get("noResults")):
            normalized_cards = []
            for raw in cards:
                if not isinstance(raw, dict):
                    continue
                card = dict(raw)
                card.setdefault("source", "boss_search_dom_fallback")
                normalized_cards.append(card)
            return {"code": 0, "zpData": {"jobList": normalized_cards}}
        if snapshot.get("error") == "search_page_load_timeout":
            waited = float(
                snapshot.get("waitedSeconds") or self.visible_page_wait_seconds
            )
            ready_state = str(snapshot.get("readyState") or "unknown")
            raise UserActionRequiredError(
                "boss_search_page_load_timeout",
                f"Boss search page did not become ready within {waited:g}s "
                f"(readyState={ready_state}, cardCount={int(snapshot.get('cardCount') or 0)})",
                "Boss 搜索页仍在加载。请保持 Job Agent 专用 Chrome 打开，等待页面出现职位列表；"
                "如果页面要求登录或安全验证，请完成后回复我“页面已就绪”。",
            )
        self._visible_read_failed(
            str(snapshot.get("lastError") or snapshot.get("error")
                or "visible search page returned no readable outcome"),
            rejection_observed,
        )

    @staticmethod
    def _visible_read_failed(last_error: str, rejection_observed: bool) -> NoReturn:
        # A missing/failed observation cannot establish a platform rejection.
        # Preserve a real API rejection, however; transport errors must not
        # erase it or authorize another automatic collection attempt.
        if rejection_observed:
            raise PlatformEnvironmentRejectedError(
                "boss",
                "Boss rejected the API request and visible-page recovery did not succeed",
                upstream_code=37,
            )
        raise UserActionRequiredError(
            "boss_search_page_unavailable",
            f"Boss search page could not be read: {last_error[:500]}",
            "无法读取 Boss 搜索页，尚不能判断平台是否拒绝。请保持 Job Agent 专用 Chrome 打开，"
            "检查页面和网络；页面可见后回复我“页面已就绪”，继续原任务。",
        )

    def _parse_job(self, raw: dict[str, Any], city_name: str = "") -> Job:
        """Parse raw Boss API job dict to the standardized Job model."""
        job_id = boss_job_id(raw)
        self._seen_ids.add(job_id)
        return parse_boss_job(raw, city_name)

    def _check_data_quality(self, raw_jobs: list[dict[str, Any]], page: int = 1) -> None:
        """Fail fast when Boss returns degraded logged-out data."""
        if page != 1:
            return
        if not raw_jobs:
            return
        empty_salary_count = sum(1 for j in raw_jobs if not j.get("salaryDesc"))
        empty_ratio = empty_salary_count / len(raw_jobs)
        if empty_ratio >= 0.8:
            raise LoginRequiredError()

    def fetch_jobs(
        self,
        query: str,
        city_code: str,
        city_name: str = "",
        page: int = 1,
        page_size: int = 15,
    ) -> list[Job]:
        """Fetch a single page of Boss jobs."""
        data = self._fetch_page(query, city_code, page, page_size)
        if data.get("code") != 0:
            return []
        raw_jobs = data.get("zpData", {}).get("jobList", [])
        self._check_data_quality(raw_jobs, page=page)
        return [
            self._parse_job(j, city_name)
            for j in raw_jobs
            if boss_job_id(j) not in self._seen_ids
        ]

    def fetch_all(
        self,
        queries: list[str],
        cities: list[dict[str, str]],
        max_pages: int = 5,
        delay: float = 3.0,
    ) -> list[Job]:
        """Fetch jobs across multiple queries, cities, and pages."""
        all_jobs: list[Job] = []
        for city in cities:
            city_code = city.get("code", "")
            city_name = city.get("name", "")
            for query in queries:
                for page in range(1, max_pages + 1):
                    jobs = self.fetch_jobs(query, city_code, city_name, page)
                    if not jobs:
                        break
                    all_jobs.extend(jobs)
                    print(f"  [Crawl] {query} @ {city_name} page {page} -> {len(jobs)} jobs")
                    time.sleep(delay)
                time.sleep(delay + 2)
        return all_jobs
