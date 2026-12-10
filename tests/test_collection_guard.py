"""Offline regression coverage for rejected-read bursts and preserved recovery."""
import hashlib
import json
from types import SimpleNamespace

import pytest

from jobagent.infra import collection_guard as guards, state
from jobagent.platforms.discovery import CollectionError


@pytest.fixture
def clock(monkeypatch):
    value = SimpleNamespace(now=1000.0, waits=[])
    def sleep(seconds):
        value.waits.append(seconds)
        value.now += seconds
    monkeypatch.setattr(guards, 'time', SimpleNamespace(time=lambda: value.now, sleep=sleep))
    return value


def test_list_and_details_share_rate_budget_across_readers_and_state_directories(tmp_path, monkeypatch, clock):
    monkeypatch.setattr(guards.random, 'choice', lambda _: 2.0)
    profile = tmp_path / 'chrome'
    starts = []
    for i in range(45):
        monkeypatch.setattr(state, 'STATE_DIR', tmp_path / str(i))
        guard = guards.CollectionGuard(profile)
        guard.call('list' if i < 7 else 'detail', lambda: starts.append(clock.now))
    assert all(b - a >= guards.MIN_INTERVAL_SECONDS for a, b in zip(starts, starts[1:]))
    for start in starts:
        assert sum(start <= t < start + guards.WINDOW_SECONDS for t in starts) <= guards.MAX_REQUESTS_PER_WINDOW
    assert guard._load()['total_requests'] == 45 and clock.waits
    assert len(guard._load()['requests']) <= guards.MAX_REQUESTS_PER_WINDOW


def test_random_delay_is_reserved_before_request_and_survives_new_reader(tmp_path, monkeypatch, clock):
    selected = iter([2.0, 5.0, 3.0])
    monkeypatch.setattr(guards.random, 'choice', lambda options: next(selected))
    profile = tmp_path / 'chrome'
    observed = []
    for _ in range(3):
        guard = guards.CollectionGuard(profile)
        def read():
            saved = guard._load()
            assert saved['inflight'] is True
            observed.append((clock.now, saved['next_read_at']))
        guard.call('detail', read)
    assert observed == [(1000.0, 1002.0), (1002.0, 1007.0), (1007.0, 1010.0)]
    assert clock.waits == [2.0, 5.0]


def test_interrupted_wait_cannot_redraw_shorter_delay(tmp_path, monkeypatch, clock):
    guard = guards.CollectionGuard(tmp_path / 'chrome')
    monkeypatch.setattr(guards.random, 'choice', lambda _: 5.0)
    guard.call('detail', lambda: None)
    original_sleep = guards.time.sleep
    def interrupt(_):
        raise KeyboardInterrupt()
    monkeypatch.setattr(guards.time, 'sleep', interrupt)
    with pytest.raises(KeyboardInterrupt):
        guard.call('detail', lambda: pytest.fail('read before wait finished'))
    assert guard._load()['next_read_at'] == 1005.0
    monkeypatch.setattr(guards.time, 'sleep', original_sleep)
    monkeypatch.setattr(guards.random, 'choice', lambda _: 2.0)
    guards.CollectionGuard(tmp_path / 'chrome').call('list', lambda: None)
    assert clock.now == 1005.0
    assert guard._load()['total_requests'] == 2


def test_legacy_budget_keeps_last_request_when_adopting_random_schedule(tmp_path, monkeypatch, clock):
    guard = guards.CollectionGuard(tmp_path / 'chrome')
    state.save_json(guard.path, {'schema_version': 1, 'requests': [1000.0], 'total_requests': 31})
    monkeypatch.setattr(guards.random, 'choice', lambda _: 5.0)
    guard.call('detail', lambda: None)
    assert clock.now == 1005.0 and guard._load()['total_requests'] == 32
    assert guard._load()['requests'] == [1000.0, 1005.0]


def test_engineering_suspension_survives_confirmation_cooldown_and_new_reader(tmp_path, clock):
    guard = guards.CollectionGuard(tmp_path / 'chrome')
    guard.block('boss_detail_request_rejected', upstream_code=36)
    original_block = guard._load()['blocked']
    guard.suspend('user_stopped_live_testing')
    clock.now += 86400
    other = guards.CollectionGuard(tmp_path / 'chrome')
    with pytest.raises(CollectionError) as error:
        other.resume(confirmed=True, check_page=lambda: pytest.fail('suspended page probe'))
    assert error.value.code == 'collection_read_suspended'
    assert error.value.details['automatic_retry_allowed'] is False
    assert error.value.details['requires_user_action'] is False
    assert 'next_suggested' not in error.value.details
    with pytest.raises(CollectionError):
        other.call('detail', lambda: pytest.fail('suspended request'))
    assert other._load()['blocked'] == original_block


@pytest.mark.parametrize('value', [True, float('nan'), -1, 1001.0])
def test_invalid_persisted_next_read_time_never_resets_pacing(tmp_path, clock, value):
    guard = guards.CollectionGuard(tmp_path / 'chrome')
    guard.path.write_text(json.dumps({'schema_version': 1, 'requests': [1000.0],
                                     'total_requests': 1, 'next_read_at': value}), encoding='utf-8')
    with pytest.raises(CollectionError) as error:
        guard.call('list', lambda: pytest.fail('invalid delay was ignored'))
    assert error.value.code == 'collection_read_state_invalid'


@pytest.mark.parametrize('upstream', [7, 36, 37, 5012, 122])
def test_first_rejection_stops_all_later_reads_and_new_reader_construction(tmp_path, monkeypatch, clock, upstream):
    from jobagent.drivers.collection_reader import CollectionReader
    from jobagent.drivers.boss import cdp_driver, chrome_manager
    profile = tmp_path / 'chrome'
    manager = SimpleNamespace(user_data_dir=profile)
    attempts = []
    def evaluate(*a, **kw):
        attempts.append(1)
        return {'result': {'value': {'code': upstream}}}
    reader = CollectionReader(driver=SimpleNamespace(manager=manager, cdp=SimpleNamespace(evaluate=evaluate)))
    url = 'https://www.zhipin.com/wapi/zpgeek/search/joblist.json'
    with pytest.raises(CollectionError) as first:
        reader.api_fetch(url)
    assert first.value.details['requires_user_action'] is True
    assert first.value.details['automatic_retry_allowed'] is False
    with pytest.raises(CollectionError, match='stopped'):
        reader.api_fetch(url)
    monkeypatch.setattr(chrome_manager, 'ChromeInstanceManager', lambda: manager)
    monkeypatch.setattr(cdp_driver, 'CDPBossDriver', lambda **kw: pytest.fail('connected before checking stop'))
    clock.now += 3600  # A later process or expired cooldown never silently clears the stop.
    with pytest.raises(CollectionError):
        CollectionReader()
    assert len(attempts) == 1


def test_workbench_boss_login_pause_leaves_the_read_permit_available(tmp_path, monkeypatch, clock):
    from jobagent.drivers.boss import page_reader
    from jobagent.drivers.collection_reader import CollectionReader

    monkeypatch.setattr(page_reader, "time", SimpleNamespace(
        monotonic=lambda: clock.now, sleep=guards.time.sleep))
    values = iter(("loading", "login", "ready", {"code": 0, "zpData": {"jobList": []}}))

    def evaluate(*args, **kwargs):
        return {"result": {"value": next(values)}}

    manager = SimpleNamespace(user_data_dir=tmp_path / "chrome")
    driver = SimpleNamespace(manager=manager, track_round=False, cdp=SimpleNamespace(evaluate=evaluate))
    reader = CollectionReader(driver=driver)
    url = "https://www.zhipin.com/wapi/zpgeek/search/joblist.json"
    with pytest.raises(CollectionError) as paused:
        reader.api_fetch(url)
    assert paused.value.code == "boss_login_required"
    assert reader._boss_guard._load()["total_requests"] == 0
    assert reader.api_fetch(url)["code"] == 0
    assert reader._boss_guard._load()["total_requests"] == 1


def test_workbench_navigates_from_city_home_before_the_guarded_read(tmp_path, monkeypatch, clock):
    from jobagent.drivers.boss import page_reader
    from jobagent.drivers.collection_reader import CollectionReader

    monkeypatch.setattr(page_reader, "time", SimpleNamespace(
        monotonic=lambda: clock.now, sleep=guards.time.sleep))
    calls = []
    values = iter(("other_boss_page", "loading", "ready", {"code": 0, "zpData": {"jobList": []}}))

    def evaluate(_expression, **kwargs):
        calls.append("request" if kwargs.get("await_promise") else "preflight")
        return {"result": {"value": next(values)}}

    def send(method, params, **_kwargs):
        calls.append((method, params))
        return {"frameId": "bound-frame"}

    driver = SimpleNamespace(manager=SimpleNamespace(user_data_dir=tmp_path / "chrome"),
                             track_round=False, cdp=SimpleNamespace(evaluate=evaluate, send=send))
    reader = CollectionReader(driver=driver)
    assert reader.api_fetch("https://www.zhipin.com/wapi/zpgeek/search/joblist.json")["code"] == 0
    assert calls == ["preflight", ("Page.navigate", {"url": "https://www.zhipin.com/web/geek/jobs"}),
                     "preflight", "preflight", "request"]
    assert reader._boss_guard._load()["total_requests"] == 1
    reader._boss_guard.assert_available()


def test_workbench_missing_page_client_does_not_consume_a_read(tmp_path, monkeypatch, clock):
    from jobagent.drivers.boss import page_reader
    from jobagent.drivers.collection_reader import CollectionReader

    monkeypatch.setattr(page_reader, "time", SimpleNamespace(
        monotonic=lambda: clock.now, sleep=guards.time.sleep))

    def evaluate(_expression, **kwargs):
        assert not kwargs.get("await_promise")
        return {"result": {"value": "client_unavailable"}}

    driver = SimpleNamespace(manager=SimpleNamespace(user_data_dir=tmp_path / "chrome"),
                             track_round=False, cdp=SimpleNamespace(evaluate=evaluate))
    reader = CollectionReader(driver=driver)
    with pytest.raises(CollectionError) as error:
        reader.api_fetch("https://www.zhipin.com/wapi/zpgeek/search/joblist.json")
    assert error.value.code == "boss_page_client_unavailable"
    assert reader._boss_guard._load()["total_requests"] == 0
    assert not reader._boss_guard.path.exists()


def test_workbench_verification_preflight_blocks_before_any_navigation(tmp_path, clock):
    from jobagent.drivers.collection_reader import CollectionReader

    def evaluate(_expression, **kwargs):
        assert not kwargs.get("await_promise")
        return {"result": {"value": "verification"}}

    driver = SimpleNamespace(manager=SimpleNamespace(user_data_dir=tmp_path / "chrome"),
                             track_round=False, cdp=SimpleNamespace(evaluate=evaluate))
    reader = CollectionReader(driver=driver)
    with pytest.raises(CollectionError) as error:
        reader.api_fetch("https://www.zhipin.com/wapi/zpgeek/search/joblist.json")
    assert error.value.code == "boss_verification_required"
    assert reader._boss_guard._load()["blocked"]["code"] == "boss_verification_required"
    assert reader._boss_guard._load()["total_requests"] == 0


def test_technical_recovery_audits_the_local_block_without_resetting_budget(tmp_path, clock):
    guard = guards.CollectionGuard(tmp_path / "chrome")

    def read():
        raise CollectionError("boss_page_client_unavailable", "fixture")

    with pytest.raises(CollectionError):
        guard.call('list', read)
    original = guard._load()
    block = original.pop("blocked")
    clock.now += guards.RECOVERY_DELAY_SECONDS
    result = guard.recover_local_preflight(confirmed=True, operator='fixture operator',
        check_page=lambda: {'ready_for_platform_work': True, 'verification_required': False,
                            'workbench_reader_ready': True})
    saved = guard._load()
    event, = saved['technical_recoveries']
    assert event == result['technical_recovery']
    assert event['reason'] == 'boss_page_client_unavailable' and event['operator'] == 'fixture operator'
    assert event["blocked_at"] == block["at"] and event["at"] == clock.now
    assert event["previous_block_sha256"] == hashlib.sha256(json.dumps(block, sort_keys=True).encode()).hexdigest()
    assert {key: value for key, value in saved.items() if key != "technical_recoveries"} == original
    guard.assert_available()


@pytest.mark.parametrize('code, upstream', [
    ('boss_page_client_unavailable', 36),
    ('boss_verification_required', None),
    ('boss_read_transport_failed', None),
])
def test_technical_recovery_refuses_platform_and_unapproved_reasons(tmp_path, clock, code, upstream):
    guard = guards.CollectionGuard(tmp_path / "chrome")
    guard.block(code, upstream_code=upstream)
    started = guard.path.read_bytes()
    clock.now += guards.RECOVERY_DELAY_SECONDS
    with pytest.raises(CollectionError, match='stopped'):
        guard.recover_local_preflight(confirmed=True, operator='fixture operator',
            check_page=lambda: pytest.fail('ineligible guard reached the browser'))
    assert guard.path.read_bytes() == started


def test_technical_recovery_requires_confirmation_cooldown_and_the_ready_reader(tmp_path, clock):
    guard = guards.CollectionGuard(tmp_path / "chrome")
    guard.block("boss_page_client_unavailable")
    started = guard.path.read_bytes()

    def no_probe():
        pytest.fail("recovery probed before eligibility was established")

    for confirmed, operator in ((False, "fixture operator"), (True, ""), (True, "fixture operator")):
        with pytest.raises(CollectionError):
            guard.recover_local_preflight(confirmed=confirmed, operator=operator, check_page=no_probe)
    clock.now += guards.RECOVERY_DELAY_SECONDS
    with pytest.raises(CollectionError):
        guard.resume(confirmed=True, check_page=no_probe)
    for observation in (
            {"ready_for_platform_work": True, "verification_required": False, "workbench_reader_ready": False},
            {"ready_for_platform_work": True, "verification_required": True, "workbench_reader_ready": True},
            {"ready_for_platform_work": False, "verification_required": False, "workbench_reader_ready": True}):
        with pytest.raises(CollectionError):
            guard.recover_local_preflight(confirmed=True, operator="fixture operator",
                                          check_page=lambda: observation)
    assert guard.path.read_bytes() == started


def test_preflight_verification_does_not_overwrite_a_concurrent_upstream_stop(tmp_path, clock):
    guard = guards.CollectionGuard(tmp_path / "chrome")
    guard.block("boss_list_request_rejected", upstream_code=36)
    started = guard.path.read_bytes()
    with pytest.raises(CollectionError) as stopped:
        guard.block("boss_verification_required")
    assert stopped.value.details["upstream_code"] == 36
    assert guard.path.read_bytes() == started


def test_same_profile_cannot_issue_concurrent_requests(tmp_path, clock):
    first = guards.CollectionGuard(tmp_path / 'chrome')
    second = guards.CollectionGuard(tmp_path / 'chrome')
    def during_read():
        with pytest.raises(CollectionError) as busy:
            second.call('detail', lambda: pytest.fail('concurrent read'))
        assert busy.value.code == 'collection_read_busy'
    first.call('list', during_read)
    assert first._load()['total_requests'] == 1


def test_confirmation_cooldown_and_visible_recovery_are_all_required(tmp_path, clock):
    guard = guards.CollectionGuard(tmp_path / 'chrome')
    guard.call('list', lambda: {})
    budget = guard._load()['requests'][:]
    guard.block('boss_detail_request_rejected', upstream_code=36)
    no_probe = lambda: pytest.fail('readiness probe before confirmation/cooldown')
    with pytest.raises(CollectionError):
        guard.resume(confirmed=False, check_page=no_probe)
    with pytest.raises(CollectionError):
        guard.resume(confirmed=True, check_page=no_probe)
    clock.now += guards.RECOVERY_DELAY_SECONDS
    for observed in ({'ready_for_platform_work': True, 'verification_required': True},
                     {'ready_for_platform_work': True},
                     {'ready_for_platform_work': False, 'verification_required': False}):
        with pytest.raises(CollectionError):
            guard.resume(confirmed=True, check_page=lambda: observed)
    result = guard.resume(confirmed=True, check_page=lambda: {
        'ready_for_platform_work': True, 'verification_required': False})
    assert not result['already_available']
    assert guard._load()['requests'] == budget and guard._load()['total_requests'] == 1
    guard.assert_available()


def test_interrupted_or_corrupt_read_state_cannot_reset_the_budget(tmp_path, clock):
    guard = guards.CollectionGuard(tmp_path / 'chrome')
    def interrupted():
        raise KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        guard.call('detail', interrupted)
    with pytest.raises(CollectionError):
        guards.CollectionGuard(tmp_path / 'chrome').call('detail', lambda: pytest.fail('replayed'))
    assert guard._load()['total_requests'] == 1
    guard.path.write_text('{unfinished', encoding='utf-8')
    with pytest.raises(CollectionError) as error:
        guard.call('detail', lambda: pytest.fail('ignored broken state'))
    assert error.value.code == 'collection_read_state_invalid'
    assert guard.path.read_text() == '{unfinished'


def test_full_jd_error_preserves_existing_charge_without_issuing_automatic_retry(monkeypatch):
    from jobagent.application import bulk_decision
    from jobagent.infra.workflow_protocol import with_contract
    monkeypatch.setattr(bulk_decision, 'upload_candidates', lambda *a, **kw: [])
    monkeypatch.setattr(bulk_decision, 'request', lambda *a, **kw: {'status': 'enrichment_required'})
    def fail(*a):
        raise CollectionError('detail_identity_mismatch', 'The response belongs to another job')
    monkeypatch.setattr(bulk_decision, '_enrich', fail)
    with pytest.raises(CollectionError) as error:
        bulk_decision.complete_decision('boss', {'discover_id': 'dis_original'}, [])
    details = error.value.details
    assert details['discover_id'] == 'dis_original' and details['no_charge'] is False
    assert details['billing_status'] == 'charged_pending_matching'
    assert details['additional_charge_on_retry'] is False
    result = with_contract({'ok': False, 'error': error.value.code, **details})
    assert result['action']['type'] == 'blocked' and 'next_suggested' not in result


def test_persisted_stop_is_visible_in_another_process(tmp_path, clock):
    import os
    import subprocess
    import sys
    guard = guards.CollectionGuard(tmp_path / 'chrome')
    guard.block('boss_detail_request_rejected', upstream_code=36)
    script = '''
import sys
from jobagent.infra.collection_guard import CollectionGuard
from jobagent.platforms.discovery import CollectionError
try:
    CollectionGuard(sys.argv[1]).call('list', lambda: sys.exit(9))
except CollectionError as exc:
    print(exc.code)
'''
    result = subprocess.run([sys.executable, '-c', script, str(tmp_path / 'chrome')],
                            env=os.environ.copy(), capture_output=True, text=True, timeout=10)
    assert result.returncode == 0 and result.stdout.strip() == 'collection_read_blocked'


def test_boss_rejected_read_that_redirects_to_login_does_not_block_guard(tmp_path, clock):
    from jobagent.drivers.collection_reader import CollectionReader

    values = iter(("ready", {"readerError": "boss_login_required"}, "ready", {"code": 0, "zpData": {"jobList": []}}))

    def evaluate(_expression, **kwargs):
        return {"result": {"value": next(values)}}

    driver = SimpleNamespace(manager=SimpleNamespace(user_data_dir=tmp_path / "chrome"),
                             track_round=False, cdp=SimpleNamespace(evaluate=evaluate))
    reader = CollectionReader(driver=driver)
    url = "https://www.zhipin.com/wapi/zpgeek/search/joblist.json"
    with pytest.raises(CollectionError) as paused:
        reader.api_fetch(url)
    assert paused.value.code == "boss_login_required"
    reader._boss_guard.assert_available()
    assert reader.api_fetch(url)["code"] == 0


def test_boss_rejected_read_with_login_message_raises_login_required_without_blocking(tmp_path, clock):
    from jobagent.drivers.collection_reader import CollectionReader

    values = iter(("ready", {"code": 1, "message": "请先登录"}))

    def evaluate(_expression, **kwargs):
        return {"result": {"value": next(values)}}

    driver = SimpleNamespace(manager=SimpleNamespace(user_data_dir=tmp_path / "chrome"),
                             track_round=False, cdp=SimpleNamespace(evaluate=evaluate))
    reader = CollectionReader(driver=driver)
    with pytest.raises(CollectionError) as paused:
        reader.api_fetch("https://www.zhipin.com/wapi/zpgeek/search/joblist.json")
    assert paused.value.code == "boss_login_required"
    reader._boss_guard.assert_available()
