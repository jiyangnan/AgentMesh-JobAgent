"""Execute the actual browser fetch script offline, with bounded byte streams."""
import json
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from jobagent.drivers.collection_reader import CollectionReader
from jobagent.platforms.detail_reader import read_detail
from jobagent.platforms.discovery import CollectionError

URLS = {
    "liepin": "https://www.liepin.com/job/123.shtml",
    "zhilian": "https://www.zhaopin.com/jobdetail/CC123.htm",
    "51job": "https://jobs.51job.com/shenzhen/123.html",
}


def document_response(platform, **options):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required for the offline fetch script test")
    evidence = {}

    def evaluate(script, **kwargs):
        assert kwargs == {"await_promise": True, "timeout": 12}
        harness = r"""
          const opts = JSON.parse(require('fs').readFileSync(0, 'utf8')), url = URL_VALUE;
          const evidence = {calls:0, cancelled:false, timerCleared:false};
          global.location = {origin:opts.origin || new URL(url).origin};
          const realTimeout = setTimeout;
          global.setTimeout = (fn, ms) => {
            evidence.abortAfter = ms;
            return opts.stall ? realTimeout(fn, 1) : 123;
          };
          global.clearTimeout = () => {evidence.timerCleared = true;};
          global.fetch = async (requested, init) => {
            evidence.calls++;
            evidence.request = {url:requested, method:init.method,
              credentials:init.credentials, redirect:init.redirect};
            const status = opts.status || 200;
            const payload = Buffer.from(opts.html || 'x'.repeat(opts.bytes || 0));
            let offset = 0;
            return {status, ok:status >= 200 && status < 300, url,
              type:opts.type || 'basic',
              headers:{get:()=>opts.contentType || 'text/html; charset=utf-8'},
              body:{getReader:()=>({
                read:async () => {
                  if (opts.stall) return new Promise((_,reject) =>
                    init.signal.addEventListener('abort',()=>reject(Error('aborted'))));
                  if (offset >= payload.length) return {done:true};
                  const value=payload.subarray(offset,offset+65536);
                  offset+=value.length;
                  return {done:false,value};
                },
                cancel:async () => {evidence.cancelled = true;}
              })}
            };
          };
        """.replace("URL_VALUE", json.dumps(URLS[platform]))
        completed = subprocess.run(
            [node, "-e", harness + "\nPromise.resolve(" + script
             + ").then(value=>console.log(JSON.stringify({value,evidence})));"],
            input=json.dumps(options), check=True, capture_output=True, text=True, timeout=10,
        )
        result = json.loads(completed.stdout)
        evidence.update(result["evidence"])
        return {"result": {"value": result["value"]}}

    driver = SimpleNamespace(manager=SimpleNamespace(), cdp=SimpleNamespace(evaluate=evaluate),
        open_url_in_new_tab=lambda *a, **kw: pytest.fail("navigation is not a fetch fallback"))
    response = CollectionReader(platform=platform, driver=driver).read_detail_document(URLS[platform])
    return response, evidence


@pytest.mark.parametrize("platform,limit", [("liepin", 1048576), ("zhilian", 4194304), ("51job", 1048576)])
@pytest.mark.parametrize("delta", [-1, 0, 1])
def test_document_limit_counts_bytes_and_cancels_only_above_cap(platform, limit, delta):
    response, evidence = document_response(platform, bytes=limit + delta)
    if delta > 0:
        assert response["unavailable"] == "size_limit" and response["html"] == ""
    else:
        assert response["bytes"] == limit + delta and len(response["html"]) == limit + delta
    assert evidence["cancelled"] is (delta > 0)
    assert evidence["calls"] == 1 and evidence["abortAfter"] == 8000 and evidence["timerCleared"]
    assert evidence["request"] == {"url": URLS[platform], "method": "GET",
                                   "credentials": "same-origin", "redirect": "manual"}


def test_multibyte_content_cannot_bypass_byte_cap():
    # A body whose character count is below the limit but byte count is above it.
    response, evidence = document_response("liepin", html="岗" * 350000)
    assert response["unavailable"] == "size_limit" and evidence["cancelled"]


def test_observed_zhilian_document_size_can_supply_full_jd():
    # Real observation was 1,863,248 bytes; content here is entirely synthetic.
    html = '<body><div class="job-description">产品职责</div><!--'
    html += 'x' * (1863248 - len((html + '--></body>').encode())) + '--></body>'
    response, _ = document_response("zhilian", html=html)
    result = read_detail(SimpleNamespace(read_detail_document=lambda _: response), "zhilian",
                         {"id": "CC123", "url": URLS["zhilian"]})
    assert result["status"] == "available" and result["jd"] == "产品职责"


@pytest.mark.parametrize("options,reason,code", [
    ({"bytes": 4194305}, "size_limit", "detail_document_too_large"),
    ({"status": 404}, "removed", "detail_job_removed"),
    ({"status": 410}, "removed", "detail_job_removed"),
    ({"type": "opaqueredirect"}, "redirect", "detail_document_redirected"),
    ({"contentType": "application/json"}, "unsupported_content", "detail_document_unsupported"),
])
def test_unavailable_reasons_are_distinct_preserved_stops(options, reason, code):
    response, _ = document_response("zhilian", **options)
    assert response["unavailable"] == reason
    reader = SimpleNamespace(read_detail_document=lambda _: response,
        open_url_in_new_tab=lambda *a, **kw: pytest.fail("must not navigate on document failure"))
    with pytest.raises(CollectionError) as error:
        read_detail(reader, "zhilian", {"id": "CC123", "url": URLS["zhilian"]})
    assert error.value.code == code
    assert error.value.details["request_preserved"] and not error.value.details["retryable"]


@pytest.mark.parametrize("status,code", [(401, "detail_user_action_required"),
    (403, "detail_user_action_required"), (429, "detail_user_action_required"),
    (412, "detail_transport_failed"), (500, "detail_transport_failed")])
def test_http_failure_status_survives_without_response_body(status, code):
    response, _ = document_response("zhilian", status=status)
    with pytest.raises(CollectionError) as error:
        read_detail(SimpleNamespace(read_detail_document=lambda _: response), "zhilian",
                    {"id": "CC123", "url": URLS["zhilian"]})
    assert error.value.code == code and error.value.details["http_status"] == status
    assert "html" not in error.value.details


def test_stalled_stream_is_aborted_and_not_misreported_as_missing_description():
    response, evidence = document_response("zhilian", stall=True)
    assert response == {"error": "detail_transport_failed"}
    assert evidence["abortAfter"] == 8000 and evidence["timerCleared"]


def test_cross_origin_is_rejected_before_fetch():
    response, evidence = document_response("51job", origin="https://we.51job.com")
    assert response == {"error": "detail_origin_unavailable"} and evidence["calls"] == 0


def test_document_placeholder_text_in_signed_url_is_not_rewritten(monkeypatch):
    url = "https://www.zhaopin.com/jobdetail/MAX_DOCUMENT_BYTES.htm"
    monkeypatch.setitem(URLS, "zhilian", url)
    response, evidence = document_response("zhilian", bytes=10)
    assert response["url"] == url and evidence["request"]["url"] == url


def test_empty_description_remains_distinct_from_unknown_document_failure():
    response = {"url": URLS["zhilian"], "html": "<body>empty</body>"}
    reader = SimpleNamespace(read_detail_document=lambda _: response)
    item = {"id": "CC123", "url": URLS["zhilian"]}
    assert read_detail(reader, "zhilian", item)["status"] == "unavailable"
    response["unavailable"] = "unexpected_reason"
    with pytest.raises(CollectionError) as error:
        read_detail(reader, "zhilian", item)
    assert error.value.code == "detail_document_unavailable"
