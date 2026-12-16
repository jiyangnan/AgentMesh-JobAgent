"""Public browser adapters that execute a signed SearchPlan serially."""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from jobagent.domain.models import Job


@dataclass
class CollectionError(RuntimeError):
    code: str
    message: str
    user_prompt: str = ""
    details: dict[str, Any] | None = None

    def __str__(self) -> str:
        return self.message


@dataclass
class CollectedPage:
    jobs: list[Job]
    exhausted: bool = False
    evidence: dict[str, Any] | None = None


_BOSS_CITY_CODES = {
    "北京": "101010100",
    "上海": "101020100",
    "广州": "101280100",
    "深圳": "101280600",
    "成都": "101270100",
    "杭州": "101210100",
    "重庆": "101040100",
    "武汉": "101200100",
    "西安": "101110100",
    "苏州": "101190400",
    "天津": "101030100",
    "南京": "101190100",
    "长沙": "101250100",
    "郑州": "101180100",
    "东莞": "101281600",
    "青岛": "101120200",
    "沈阳": "101070100",
    "宁波": "101210400",
    "昆明": "101290100",
    "合肥": "101220100",
    "佛山": "101280800",
    "福州": "101230100",
    "厦门": "101230200",
    "济南": "101120100",
    "无锡": "101190200",
    "大连": "101070200",
    "南昌": "101240100",
    "贵阳": "101260100",
    "南宁": "101300100",
}


def _fallback_id(job: Job) -> str:
    seed = f"{job.platform}|{job.url}|{job.name}|{job.company}|{job.city}"
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]


def _job_id(platform: str, job: Job) -> str:
    raw = job.raw_data if isinstance(job.raw_data, dict) else {}
    if platform == "linkedin":
        from jobagent.platforms.linkedin.collect import detail_id
        identifier = detail_id(job.url)
        if not identifier or identifier != raw.get("id"):
            raise CollectionError("linkedin_detail_identity_mismatch", "Candidate identity must match its current detail URL")
        return identifier
    if platform == "boss":
        from jobagent.platforms.boss.parser import boss_job_id

        return boss_job_id(raw) or _fallback_id(job)
    if platform == "liepin":
        from jobagent.platforms.liepin.parser import liepin_job_id

        return liepin_job_id(raw) or _fallback_id(job)
    if platform == "zhilian":
        from jobagent.platforms.zhilian.parser import zhilian_job_id

        return zhilian_job_id(raw) or _fallback_id(job)
    if platform == "51job":
        from jobagent.platforms.job51.parser import job51_job_id

        return job51_job_id(raw) or _fallback_id(job)
    return _fallback_id(job)


def job_to_candidate(platform: str, job: Job) -> dict[str, Any]:
    raw = job.raw_data if isinstance(job.raw_data, dict) else {}
    area = "·".join(part for part in (job.city, job.area) if part)
    candidate = {
        "id": _job_id(platform, job),
        "title": job.name,
        "company": job.company or None,
        "area": area or None,
        "salary": job.salary or None,
        "experience": job.experience or None,
        "degree": job.degree or None,
        "skills": job.skills or None,
        "company_size": raw.get("companySize") or raw.get("companyScale"),
        "industry": raw.get("industry") or raw.get("industryName"),
        "finance_stage": raw.get("financeStage") or raw.get("financingStage"),
        "boss_name": job.boss or raw.get("bossName"),
        "boss_title": raw.get("bossTitle") or raw.get("recruiterTitle"),
        "url": job.url or None,
        "security_id": raw.get("securityId") or raw.get("security_id"),
        "jd": raw.get("jobDesc") or raw.get("description"),
    }
    if platform == "linkedin":
        candidate["linkedin"] = deepcopy(raw.get("linkedin"))
    return {key: value for key, value in candidate.items() if value is not None}


def _collect_boss(
    query: dict[str, Any],
    page: int,
    limit: int,
    driver,
    wait_seconds: int,
) -> list[Job]:
    from jobagent.platforms.boss.collect import BossDataDriver

    city = str(query.get("city") or "").replace("市", "")
    code = _BOSS_CITY_CODES.get(city)
    if not code:
        raise CollectionError(
            "unsupported_city",
            f"Boss adapter does not have a city code for {city or 'empty city'}",
        )
    collector = BossDataDriver(
        driver=driver,
        visible_page_wait_seconds=wait_seconds,
    )
    return collector.fetch_jobs(
        str(query.get("keyword") or ""),
        code,
        city_name=city,
        page=page,
        # Changing pageSize near the target changes the upstream page offset
        # and returns earlier jobs. Trim only after extracting the whole page.
        page_size=15 if getattr(driver, "bulk_readonly", False) else min(15, limit),
    )


def _collect_web_platform(
    platform: str,
    query: dict[str, Any],
    page: int,
    limit: int,
    driver,
    wait_seconds: int,
    login_verification: dict[str, Any] | None = None,
    progress_callback: Callable[..., None] | None = None,
    excluded_ids: set[str] | None = None,
    location_resolution: dict[str, Any] | None = None,
    radius_resolution: dict[str, Any] | None = None,
) -> CollectedPage:
    if platform == "linkedin":
        return driver.collect_page(query, page, limit, excluded_ids=excluded_ids,
                                   **({"radius_resolution": radius_resolution} if radius_resolution is not None else {}),
                                   **({"location_resolution": location_resolution} if location_resolution is not None else {}))
    if platform == "liepin":
        from jobagent.platforms.liepin.collect import LiepinReadOnlyCollector

        collector = LiepinReadOnlyCollector(driver=driver)
    elif platform == "zhilian":
        from jobagent.platforms.zhilian.collect import ZhilianReadOnlyCollector

        collector = ZhilianReadOnlyCollector(
            driver=driver,
            login_verification=login_verification,
            progress_callback=progress_callback,
        )
    elif platform == "51job":
        from jobagent.platforms.job51.collect import Job51ReadOnlyCollector

        collector = Job51ReadOnlyCollector(driver=driver)
    else:
        raise CollectionError("unsupported_platform", f"Unsupported platform: {platform}")
    collect_kwargs = {
        "query": str(query.get("keyword") or ""),
        "city": str(query.get("city") or ""),
        "limit": 40 if getattr(driver, "bulk_readonly", False) else min(40, limit),
        "wait_seconds": wait_seconds,
        "page": page,
        "pages": 1,
        "page_delay": 0,
    }
    if platform == "zhilian":
        collect_kwargs["detail_limit"] = 0 if getattr(driver, "bulk_readonly", False) else min(40, limit)
    result = collector.collect(**collect_kwargs)
    if not result.ok:
        payload = result.to_payload(include_snapshot=False)
        raise CollectionError(
            result.error or "collection_failed",
            str(payload.get("message") or result.error or "Collection failed"),
            user_prompt=str(payload.get("user_prompt") or ""),
            details=payload,
        )
    snapshot = result.snapshot if isinstance(result.snapshot, dict) else {}
    return CollectedPage(
        jobs=result.jobs,
        exhausted=(
            platform in {"zhilian", "liepin", "51job"}
            and (
                str(snapshot.get("terminationReason") or "")
                in {"pagination_exhausted", "no_results", "last_page"}
                or bool(snapshot.get("paginationExhausted"))
            )
        ),
    )


def collect_from_search_plan(
    plan: dict[str, Any],
    *,
    wait_seconds: int = 6,
    page_delay: float = 2.0,
    driver=None,
    login_verification: dict[str, Any] | None = None,
    progress_callback: Callable[..., None] | None = None,
    resume_progress: dict[str, Any] | None = None,
    checkpoint_callback: Callable[[dict[str, Any]], None] | None = None,
    repair_collection: bool = False,
) -> list[dict[str, Any]]:
    from jobagent.drivers.boss import create_driver
    from jobagent.infra.exceptions import (
        LoginRequiredError,
        PlatformEnvironmentRejectedError,
        UserActionRequiredError,
    )

    platform = str(plan["platform"])
    ceiling = 1000 if plan.get("discovery_contract_version") == 2 else 100
    candidate_limit = int(plan.get("candidate_limit", 100))
    if not 1 <= candidate_limit <= ceiling:
        raise CollectionError("candidate_limit_invalid", "Signed candidate limit is unsupported")
    queries = list(plan.get("queries") or [])
    if not queries:
        raise CollectionError("empty_search_plan", "SearchPlan contains no queries")
    max_pages = max(int(query.get("page_limit", 1)) for query in queries)
    candidates, completed_pages, exhausted_queries = _restore_progress(
        resume_progress, queries=queries, candidate_limit=candidate_limit
    )
    bulk = plan.get("discovery_contract_version") == 2
    saved_repair = (resume_progress or {}).get("repair")
    repair = deepcopy(saved_repair)
    if repair_collection and saved_repair is None:
        if (platform != "liepin" or not bulk or not 0 < len(candidates) < candidate_limit
                or not completed_pages or (resume_progress or {}).get("stop_reason") != "collection_query_budget_reached"):
            raise CollectionError("collection_repair_not_allowed",
                "Only a preserved, incomplete Liepin query-limit extraction can be repaired",
                details={"request_preserved": True, "no_charge": True, "retryable": False})
        from jobagent.platforms.liepin.selectors import LIEPIN_SELECTOR_VERSION
        repair = {"selector_version": LIEPIN_SELECTOR_VERSION,
                  "source_completed_pages": [list(item) for item in sorted(completed_pages)],
                  "original_candidate_count": len(candidates),
                  "original_progress": deepcopy(resume_progress),
                  "completed_pages": [], "page_fingerprints": {}}
    repair_pages: set[tuple[int, int]] = set()
    repair_source: set[tuple[int, int]] = set()
    if repair is not None:
        from jobagent.platforms.liepin.selectors import LIEPIN_SELECTOR_VERSION
        try:
            repair_pages = {tuple(item) for item in repair["completed_pages"]}
            repair_source = {tuple(item) for item in repair["source_completed_pages"]}
            valid_repair = (platform == "liepin" and bulk
                and repair["selector_version"] == LIEPIN_SELECTOR_VERSION
                and 0 < repair["original_candidate_count"] <= len(candidates)
                and candidates[:repair["original_candidate_count"]] == repair["original_progress"]["candidates"]
                and repair["original_progress"]["stop_reason"] == "collection_query_budget_reached"
                and repair_source == completed_pages and repair_pages <= repair_source
                and all(len(item) == 2 for item in repair_source)
                and isinstance(repair["page_fingerprints"], dict))
        except (KeyError, TypeError, ValueError):
            valid_repair = False
        if not valid_repair:
            raise CollectionError("collection_repair_not_allowed", "Preserved collection repair context is invalid",
                details={"request_preserved": True, "no_charge": True, "retryable": False})
    seen = {str(item["id"]) for item in candidates}
    if bulk:
        # Verified prior deliveries do not consume this round's candidate
        # target. The signed snapshot stays fixed across checkpoint resumes.
        seen.update(plan.get("excluded_delivered_ids", []))
    page_fingerprints = deepcopy((resume_progress or {}).get("page_fingerprints", {}))
    query_observations = deepcopy((resume_progress or {}).get("query_observations", {}))
    location_resolutions = deepcopy((resume_progress or {}).get("location_resolutions", {}))
    location_answers = deepcopy((resume_progress or {}).get("location_answers", {}))
    if platform == "linkedin" and not all(isinstance(value, dict) for value in (query_observations, location_resolutions, location_answers)):
        raise CollectionError("collection_checkpoint_invalid", "Saved LinkedIn query observations are invalid")
    if platform == "linkedin":
        from jobagent.infra.protocol import digest_payload
        target_keys = {digest_payload(q["location"]) for q in queries}
        if any(key not in target_keys or not isinstance(value, dict) or value.get("target_digest") != key
               for key, value in location_resolutions.items()):
            raise CollectionError("collection_checkpoint_invalid", "Saved native locations belong to another scope")
        if (resume_progress or {}).get("location_prompt") or (resume_progress or {}).get("radius_prompt"):
            raise CollectionError("linkedin_location_confirmation_required", "Answer the preserved location card before searching")
    active_fingerprints = repair["page_fingerprints"] if repair is not None else page_fingerprints
    prior_seconds = float((resume_progress or {}).get("elapsed_seconds", 0))
    started = time.monotonic()
    stop_reason = ""
    if platform == "linkedin" and driver is None:
        from jobagent.platforms.linkedin.collect import LinkedInCollectionReader
        reader = LinkedInCollectionReader()
        try:
            return collect_from_search_plan(plan, wait_seconds=wait_seconds, page_delay=page_delay, driver=reader,
                login_verification=login_verification, progress_callback=progress_callback,
                resume_progress=resume_progress, checkpoint_callback=checkpoint_callback,
                repair_collection=repair_collection)
        finally:
            reader.disconnect()
    owns_driver = driver is None
    driver = driver or create_driver(platform=platform)

    def checkpoint() -> None:
        if checkpoint_callback is not None:
            if repair is not None:
                repair["completed_pages"] = [list(item) for item in sorted(repair_pages)]
                repair_snapshot = {
                    **repair,
                    "completed_pages": [list(item) for item in repair["completed_pages"]],
                    "page_fingerprints": dict(repair["page_fingerprints"]),
                }
            else:
                repair_snapshot = None
            checkpoint_callback({
                "candidates": list(candidates),
                "completed_pages": [list(item) for item in sorted(completed_pages)],
                "exhausted_queries": sorted(exhausted_queries),
                **({"page_fingerprints": page_fingerprints,
                    "elapsed_seconds": round(prior_seconds + time.monotonic() - started, 3),
                    "stop_reason": stop_reason} if bulk else {}),
                **({"repair": repair_snapshot} if repair_snapshot is not None else {}),
                **({"query_observations": deepcopy(query_observations)} if platform == "linkedin" else {}),
                **({"location_resolutions": deepcopy(location_resolutions), "location_answers": deepcopy(location_answers)}
                   if platform == "linkedin" else {}),
                **({"radius_answers": deepcopy((resume_progress or {}).get("radius_answers", {}))} if platform == "linkedin" else {}),
            })

    def complete_page(query_index: int, page: int) -> None:
        (repair_pages if repair is not None else completed_pages).add((query_index, page))

    if repair_collection and saved_repair is None:
        checkpoint()  # Persist the bounded repair before the first browser read.

    try:
        for page in range(1, max_pages + 1):
            for query_index, query in enumerate(queries):
                if query_index in exhausted_queries:
                    continue
                if repair is not None:
                    if (query_index, page) not in repair_source or (query_index, page) in repair_pages:
                        continue
                elif (query_index, page) in completed_pages:
                    continue
                if page > int(query.get("page_limit", 1)):
                    continue
                remaining = candidate_limit - len(candidates)
                if remaining <= 0:
                    return candidates
                if bulk and (len(repair_pages if repair is not None else completed_pages) >= plan["page_budget"] or prior_seconds + time.monotonic() - started >= plan["collection_time_budget_seconds"]):
                    stop_reason = "collection_budget_reached"
                    checkpoint()
                    raise CollectionError(stop_reason, "Collection budget reached; the partial pool is preserved",
                        user_prompt="已达到本次采集预算。可确认使用已采集结果，或保留当前进度。",
                        details={"retryable": False, "requires_user_action": True, "request_preserved": True,
                                 "collected_candidate_count": len(candidates),
                                 "partial_result_command": f"jobagent {platform} discover --accept-partial"})
                progress_details = {
                    "platform": platform,
                    "query_index": query_index + 1,
                    "query_count": len(queries),
                    "page": page,
                    "page_limit": int(query.get("page_limit", 1)),
                    **({"repair_collection": True} if repair is not None else {}),
                }
                if progress_callback is not None:
                    progress_callback(
                        "collection_query_page_started",
                        **progress_details,
                    )
                if platform == "boss":
                    jobs = _collect_boss(
                        query,
                        page,
                        remaining,
                        driver,
                        wait_seconds,
                    )
                else:
                    if progress_callback is None:
                        collected_page = _collect_web_platform(
                            platform,
                            query,
                            page,
                            remaining,
                            driver,
                            wait_seconds,
                            login_verification,
                            **({"excluded_ids": seen, "location_resolution": location_resolutions.get(digest_payload(query["location"])), "radius_resolution": plan.get("radius_resolutions", {}).get(query.get("target_key"))}
                               if platform == "linkedin" else {}),
                        )
                    else:
                        collected_page = _collect_web_platform(
                            platform,
                            query,
                            page,
                            remaining,
                            driver,
                            wait_seconds,
                            login_verification,
                            progress_callback,
                            **({"excluded_ids": seen, "location_resolution": location_resolutions.get(digest_payload(query["location"])), "radius_resolution": plan.get("radius_resolutions", {}).get(query.get("target_key"))}
                               if platform == "linkedin" else {}),
                        )
                    if isinstance(collected_page, CollectedPage):
                        jobs = collected_page.jobs
                        query_exhausted = collected_page.exhausted
                        if platform == "linkedin" and collected_page.evidence is not None:
                            query_observations[f"{query_index}:{page}"] = deepcopy(collected_page.evidence)
                    else:
                        # Keep test adapters and older internal callers source
                        # compatible while public clients roll forward.
                        jobs = collected_page
                        query_exhausted = platform == "zhilian" and not jobs
                    # ``page_limit`` is an upper bound. Explicit no-results and
                    # verified pagination boundaries retire only this query.
                    if query_exhausted:
                        exhausted_queries.add(query_index)
                if progress_callback is not None:
                    progress_callback(
                        "collection_query_page_completed",
                        **progress_details,
                        candidate_count=len(jobs),
                        query_exhausted=bool(
                            query_index in exhausted_queries
                        ),
                    )
                if bulk and jobs:
                    fingerprint = hashlib.sha256("|".join(sorted(_job_id(platform, j) for j in jobs)).encode()).hexdigest()
                    previous = active_fingerprints.get(str(query_index), [])
                    if fingerprint in previous:
                        stop_reason = "collection_page_not_advancing"
                        checkpoint()
                        raise CollectionError(stop_reason, "This query returned an earlier page; progress is preserved",
                            details={"request_preserved": True, "retryable": False,
                                     "partial_result_command": f"jobagent {platform} discover --accept-partial",
                                     "collected_candidate_count": len(candidates)})
                    active_fingerprints[str(query_index)] = previous + [fingerprint]
                if platform == "boss" and not jobs:
                    exhausted_queries.add(query_index)
                for job in jobs:
                    candidate = job_to_candidate(platform, job)
                    if candidate["id"] in seen:
                        continue
                    seen.add(candidate["id"])
                    candidates.append(candidate)
                    if len(candidates) >= candidate_limit:
                        complete_page(query_index, page)
                        checkpoint()
                        return candidates
                complete_page(query_index, page)
                checkpoint()
                if page_delay > 0:
                    time.sleep(page_delay)
    except CollectionError as exc:
        if platform == "linkedin":
            if exc.code in {"linkedin_location_selection_required", "linkedin_radius_selection_required"}:
                exc.details.update(query_index=query_index, page=page)
            checkpoint()
        raise
    except UserActionRequiredError as exc:
        raise CollectionError(
            exc.code,
            str(exc),
            user_prompt=exc.user_prompt,
        ) from exc
    except LoginRequiredError as exc:
        raise CollectionError(
            "login_required",
            f"{platform} requires login before Discover can continue",
            user_prompt=f"请在已经打开的浏览器中登录 {platform}，完成后回复我“已登录”。",
        ) from exc
    except PlatformEnvironmentRejectedError as exc:
        raise CollectionError(
            "platform_environment_rejected",
            str(exc),
            details={
                "platform": exc.platform,
                "upstream_code": exc.upstream_code,
            },
        ) from exc
    finally:
        if owns_driver and callable(getattr(driver, "disconnect", None)):
            driver.disconnect()

    if bulk and candidates and len(candidates) < candidate_limit and len(exhausted_queries) < len(queries):
        stop_reason = "collection_query_budget_reached"
        checkpoint()
        raise CollectionError(stop_reason, "Search page limits reached; the partial pool is preserved",
            user_prompt="已达到查询页数上限。请确认是否使用目前已采集的结果。",
            details={"retryable": False, "requires_user_action": True, "request_preserved": True,
                     "collected_candidate_count": len(candidates),
                     "partial_result_command": f"jobagent {platform} discover --accept-partial"})
    if not candidates:
        raise CollectionError(
            "no_candidates",
            "All signed search queries completed without matching jobs; no credits were charged",
            user_prompt=(
                "The signed search plan completed without matching jobs. "
                f"Review the empty result, then confirm whether to skip {platform} "
                "and continue to the next platform."
            ),
            details={
                "retryable": False,
                "requires_user_action": True,
                "search_exhausted": True,
                "next_suggested": (
                    f"jobagent round skip --platform {platform} --confirm-skip"
                ),
            },
        )
    return candidates


def _restore_progress(
    progress: dict[str, Any] | None,
    *,
    queries: list[dict[str, Any]],
    candidate_limit: int,
) -> tuple[list[dict[str, Any]], set[tuple[int, int]], set[int]]:
    if progress is None:
        return [], set(), set()
    def require(condition: bool) -> None:
        if not condition:
            raise ValueError("Invalid collection progress")
    try:
        candidates = progress["candidates"]
        pages = progress["completed_pages"]
        exhausted = progress["exhausted_queries"]
        require(isinstance(candidates, list) and len(candidates) <= candidate_limit)
        require(all(isinstance(item, dict) and str(item.get("id") or "") for item in candidates))
        require(len({str(item["id"]) for item in candidates}) == len(candidates))
        require(isinstance(pages, list) and isinstance(exhausted, list))
        require(all(
            isinstance(item, list) and len(item) == 2
            and all(type(value) is int for value in item)
            and 0 <= item[0] < len(queries)
            and 1 <= item[1] <= int(queries[item[0]].get("page_limit", 1))
            for item in pages
        ))
        completed = {tuple(item) for item in pages}
        require(len(completed) == len(pages))
        require(all(type(index) is int and 0 <= index < len(queries) for index in exhausted))
        require(all(any(index == item[0] for item in completed) for index in exhausted))
        # Every completed page must have all earlier pages of that query.
        require(all((index, prior) in completed for index, page in completed for prior in range(1, page)))
    except (KeyError, TypeError, ValueError) as exc:
        raise CollectionError(
            "collection_checkpoint_invalid",
            "Saved collection progress is invalid; no browser action was taken",
            user_prompt="采集断点无法安全校验，已保留原请求与数据。请联系支持，不要新建轮次或删除本地状态。",
            details={"retryable": False, "requires_user_action": True},
        ) from exc
    return list(candidates), completed, set(exhausted)
