"""51JOB explicit DOM reads use one bound tab and no recruiting controls."""
import json
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from jobagent.drivers import rendered_detail as rendered
from jobagent.drivers.collection_reader import CollectionReader
from jobagent.platforms.detail_reader import read_detail
from jobagent.platforms.discovery import CollectionError

URL = "https://jobs.51job.com/shenzhen/174329874.html"
ITEM = {"id": "174329874", "url": URL}


def snapshot(url=URL, **overrides):
    return {"url": url, "start_url": url, "ready": "complete", "count": 1, "visible": True,
            "restricted": False, "login": False, "jd": "岗位职责：负责产品规划。", "too_large": False, **overrides}


class Clock:
    now = 0
    def monotonic(self): return self.now
    def sleep(self, value): self.now += value


class CDP:
    connected = True
    def __init__(self, states=None):
        self.states = [snapshot("https://we.51job.com/pc/search"), *(states or [snapshot()])]
        self.calls = []
        self.navigation = {"frameId": "same-tab"}
        self.fail_at = None

    def evaluate(self, script, **kwargs):
        self.calls.append(("Runtime.evaluate", kwargs))
        assert script == rendered.SNAPSHOT
        assert kwargs["strict_deadline"] and 0 < kwargs["timeout"] <= 5
        if self.fail_at == len(self.calls):
            raise RuntimeError("synthetic CDP timeout")
        value = self.states.pop(0) if len(self.states) > 1 else self.states[0]
        return {"result": {"value": value}}

    def send(self, method, params, **kwargs):
        self.calls.append((method, kwargs))
        assert method == "Page.navigate" and params == {"url": URL}
        assert kwargs["strict_deadline"] and 0 < kwargs["timeout"] <= 5
        if self.fail_at == len(self.calls):
            raise RuntimeError("synthetic navigation timeout")
        return self.navigation


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(rendered.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(rendered.time, "sleep", clock.sleep)
    return clock


def test_one_bound_tab_and_exact_jd_no_reconnect_or_click(clock):
    cdp = CDP([snapshot(ready="loading"), snapshot()])
    assert rendered.read_rendered_51job(cdp, URL) == {"url": URL, "jd": "岗位职责：负责产品规划。"}
    assert [c[0] for c in cdp.calls] == ["Runtime.evaluate", "Page.navigate", "Runtime.evaluate", "Runtime.evaluate"]
    assert clock.now == 0.25


@pytest.mark.parametrize("value,code", [
    (snapshot("https://jobs.51job.com/shenzhen/999.html"), "detail_identity_mismatch"),
    (snapshot("https://example.invalid/shenzhen/174329874.html"), "detail_identity_mismatch"),
    (snapshot("https://jobs.51job.com/login"), "detail_user_action_required"),
    (snapshot("https://jobs.51job.com/verify/index.html"), "detail_user_action_required"),
    (snapshot(start_url="https://jobs.51job.com/shenzhen/999.html"), "detail_identity_mismatch"),
    (snapshot(restricted=True), "detail_user_action_required"),
    (snapshot(login=True), "detail_user_action_required"),
    (snapshot(count=2), "detail_description_ambiguous"),
    (snapshot(count="1"), "detail_read_failed"),
    (snapshot(too_large=True), "detail_content_too_large"),
    (snapshot(jd="x" * 20001), "detail_content_too_large"),
    ({"ok": False, "error": "synthetic CDP failure"}, "detail_read_failed"),
])
def test_bad_destination_and_ambiguous_content_stop_without_other_actions(clock, value, code):
    cdp = CDP([value])
    with pytest.raises(CollectionError) as error:
        rendered.read_rendered_51job(cdp, URL)
    assert error.value.code == code and error.value.details["request_preserved"]
    assert len(cdp.calls) == 3


@pytest.mark.parametrize("source", ["https://www.zhipin.com/", "http://we.51job.com/", "https://we.51job.com/login"])
def test_wrong_or_logged_out_source_cannot_navigate(source, clock):
    cdp = CDP()
    cdp.states[0] = snapshot(source)
    with pytest.raises(CollectionError):
        rendered.read_rendered_51job(cdp, URL)
    assert [c[0] for c in cdp.calls] == ["Runtime.evaluate"]


@pytest.mark.parametrize("state,code", [(snapshot(ready="loading"), "detail_navigation_timeout"),
    (snapshot(count=0, jd=""), "detail_description_missing"),
    (snapshot(visible=False), "detail_description_missing")])
def test_wait_is_bounded_even_when_description_never_arrives(clock, state, code):
    cdp = CDP([state])
    with pytest.raises(CollectionError) as error:
        rendered.read_rendered_51job(cdp, URL)
    assert error.value.code == code
    assert 29 <= clock.now <= 30
    assert sum(c[0] == "Page.navigate" for c in cdp.calls) == 1


@pytest.mark.parametrize("call", [1, 2, 3])
def test_each_cdp_failure_stops_instead_of_retrying_or_reconnecting(clock, call):
    cdp = CDP()
    cdp.fail_at = call
    with pytest.raises(CollectionError, match="preserved") as error:
        rendered.read_rendered_51job(cdp, URL)
    assert error.value.code == "detail_transport_failed" and len(cdp.calls) == call


def test_navigation_and_all_polls_share_total_budget(clock):
    cdp = CDP([snapshot(ready="loading")])
    original = cdp.evaluate
    def slow(*args, **kwargs):
        clock.sleep(kwargs["timeout"])
        return original(*args, **kwargs)
    cdp.evaluate = slow
    with pytest.raises(CollectionError) as error:
        rendered.read_rendered_51job(cdp, URL)
    assert error.value.code == "detail_navigation_timeout" and clock.now <= 30
    assert cdp.calls[-1][1]["timeout"] < 5


def test_only_evidenced_jobs_host_path_supported_and_connected_tab_required():
    cdp = CDP()
    with pytest.raises(CollectionError) as error:
        rendered.read_rendered_51job(cdp, "https://we.51job.com/pc/jobdetail?jobId=174329874")
    assert error.value.code == "detail_rendered_unsupported" and not cdp.calls
    cdp.connected = False
    with pytest.raises(CollectionError) as error:
        rendered.read_rendered_51job(cdp, URL)
    assert error.value.code == "detail_transport_failed" and not cdp.calls


@pytest.mark.parametrize("count", [0, 1, 2])
def test_actual_dom_script_excludes_outer_container_and_duplicate_content(count):
    node = shutil.which("node")
    if not node: pytest.skip("Node.js required for offline DOM extraction")
    script = r"""
      const inner = {innerText:'职责末尾证据',getClientRects:()=>[1]};
      const outer = {innerText:'竞争力分析 薪资福利 职责末尾证据',getClientRects:()=>[1]};
      global.location={href:URL};
      global.document={readyState:'complete',body:{innerText:'职位描述'},
        querySelectorAll:s=>s==='.job_msg'?Array(COUNT).fill(inner):s==='.job-detail'?[outer,inner]:[]};
    """.replace("URL", json.dumps(URL)).replace("COUNT", str(count))
    response = subprocess.run([node, "-e", script + "console.log(JSON.stringify(" + rendered.SNAPSHOT + "))"],
                              check=True, capture_output=True, text=True)
    value = json.loads(response.stdout)
    assert value["count"] == count
    assert value["jd"] == ("职责末尾证据" if count == 1 else "")


def test_collection_reader_default_never_navigates_and_explicit_51job_opt_in_does():
    class Background:
        def evaluate(self, *_args, **kwargs):
            assert "strict_deadline" not in kwargs
            return {"result": {"value": {"error": "detail_origin_unavailable"}}}
        def send(self, *_args, **_kwargs): pytest.fail("default detail read navigated")
    driver = SimpleNamespace(manager=SimpleNamespace(), cdp=Background())
    with pytest.raises(CollectionError) as error:
        read_detail(CollectionReader("51job", driver=driver), "51job", ITEM)
    assert error.value.code == "detail_origin_unavailable"
    driver.cdp = CDP()
    reader = CollectionReader("51job", driver=driver, rendered_detail_platforms={"51job"})
    assert read_detail(reader, "51job", ITEM)["status"] == "available"
    assert sum(c[0] == "Page.navigate" for c in driver.cdp.calls) == 1


def test_opt_in_cannot_enable_an_unreviewed_platform():
    with pytest.raises(ValueError):
        CollectionReader("liepin", driver=SimpleNamespace(manager=SimpleNamespace()),
                         rendered_detail_platforms={"liepin"})


@pytest.mark.parametrize("source", ["https://we.51job.com/pc/search", "https://jobs.51job.com/shenzhen/123.html"])
def test_navigation_may_still_observe_the_exact_prior_document(clock, source):
    cdp = CDP([snapshot(source), snapshot()])
    cdp.states[0] = snapshot(source)
    assert rendered.read_rendered_51job(cdp, URL)["jd"] == "岗位职责：负责产品规划。"
    assert len(cdp.calls) == 4 and clock.now == 0.25


def test_old_document_never_commits_then_stops_as_navigation_timeout(clock):
    cdp = CDP([snapshot("https://we.51job.com/pc/search")])
    with pytest.raises(CollectionError) as error:
        rendered.read_rendered_51job(cdp, URL)
    assert error.value.code == "detail_navigation_timeout" and 29 <= clock.now <= 30


def test_after_target_is_seen_return_to_old_document_is_not_pending_navigation(clock):
    source = "https://we.51job.com/pc/search"
    cdp = CDP([snapshot(ready="loading"), snapshot(source)])
    with pytest.raises(CollectionError) as error:
        rendered.read_rendered_51job(cdp, URL)
    assert error.value.code == "detail_identity_mismatch"


def test_search_title_verification_words_do_not_block_initial_navigation(clock):
    cdp = CDP()
    cdp.states[0] = snapshot("https://we.51job.com/pc/search", restricted=True)
    assert rendered.read_rendered_51job(cdp, URL)["jd"] == "岗位职责：负责产品规划。"


@pytest.mark.parametrize("wall", ["", "请完成验证", "iframe"])
def test_security_product_jd_is_not_a_verification_wall_but_actual_wall_still_stops(wall, clock):
    node = shutil.which("node")
    if not node: pytest.skip("Node.js required for offline DOM extraction")
    script = r"""
      const jd='负责账号安全验证产品，设计登录后继续等用户流程。';
      const inner={innerText:jd,getClientRects:()=>[1]};
      const frame={src:'https://verify.51job.com/captcha',getClientRects:()=>[1]};
      global.location={href:URL};
      global.document={readyState:'complete',body:{innerText:jd+WALL},
        querySelectorAll:s=>s==='.job_msg'?[inner]:s==='iframe'&&WALL==='iframe'?[frame]:[]};
    """.replace("URL", json.dumps(URL)).replace("WALL", json.dumps(wall))
    completed = subprocess.run([node, "-e", script + "console.log(JSON.stringify(" + rendered.SNAPSHOT + "))"],
                               check=True, capture_output=True, text=True)
    cdp = CDP([json.loads(completed.stdout)])
    if wall:
        with pytest.raises(CollectionError) as error:
            rendered.read_rendered_51job(cdp, URL)
        assert error.value.code == "detail_user_action_required"
    else:
        assert "账号安全验证产品" in rendered.read_rendered_51job(cdp, URL)["jd"]


@pytest.mark.parametrize("call,stage", [(1, "pre_navigation_snapshot"),
    (2, "navigation"), (3, "post_navigation_snapshot")])
def test_transport_diagnostic_identifies_call_without_followup_or_secret(clock, call, stage):
    cdp = CDP()
    cdp.fail_at = call
    with pytest.raises(CollectionError) as error:
        rendered.read_rendered_51job(cdp, URL)
    assert error.value.details["diagnostic"] == {
        "stage": stage, "exception_type": "RuntimeError", "elapsed_ms": 0}
    assert len(cdp.calls) == call
    assert "synthetic" not in json.dumps(error.value.details)


def test_disconnected_diagnostic_requires_no_browser_call(clock):
    cdp = CDP()
    cdp.connected = False
    with pytest.raises(CollectionError) as error:
        rendered.read_rendered_51job(cdp, URL)
    assert error.value.details["diagnostic"] == {
        "stage": "connection_check", "exception_type": "not_connected", "elapsed_ms": 0}
    assert not cdp.calls


@pytest.mark.parametrize("before", [True, False])
def test_observed_platform_challenge_stops_without_another_read_or_navigation(clock, before):
    cdp = CDP([snapshot(count=0, jd="", ready="loading", platform_challenge=True)])
    if before:
        cdp.states[0] = snapshot("https://we.51job.com/pc/search", count=0, jd="", platform_challenge=True)
    with pytest.raises(CollectionError) as error:
        rendered.read_rendered_51job(cdp, URL)
    assert error.value.code == "detail_platform_challenge"
    assert error.value.details["retryable"] is False
    assert error.value.details["requires_user_action"] is True
    assert "恢复原任务" not in error.value.user_prompt
    assert len(cdp.calls) == (1 if before else 3)


@pytest.mark.parametrize("marker,count,expected", [
    ("aliyun_waf_aa", 0, True), ("aliyun_waf_oo", 0, True), ("aliyun_waf_00", 0, True),
    ("aliyun_waf_aa", 1, False), ("unknown", 0, False), ("", 0, False),
])
def test_actual_dom_only_recognizes_evidenced_waf_markers_without_jd(marker, count, expected):
    node = shutil.which("node")
    if not node: pytest.skip("Node.js required for offline DOM extraction")
    setup = r"""
      global.location={href:URL};
      const meta={getAttribute:()=>MARKER,content:'private-challenge-token'};
      const jd={innerText:'负责aliyun_waf_aa产品规划',getClientRects:()=>[1]};
      global.document={readyState:'loading',body:{innerText:'aliyun_waf_aa'},
        querySelectorAll:s=>s==='.job_msg'?Array(COUNT).fill(jd):s==='meta[name]'?[meta]:[]};
    """.replace("URL", json.dumps(URL)).replace("MARKER", json.dumps(marker)).replace("COUNT", str(count))
    result = subprocess.run([node, "-e", setup + "console.log(JSON.stringify(" + rendered.SNAPSHOT + "))"],
                            check=True, capture_output=True, text=True)
    value = json.loads(result.stdout)
    assert value["platform_challenge"] is expected
    assert "private-challenge-token" not in result.stdout
