"""Close the Workbench browser protocol against isolated official-shaped pages."""

import pytest
from tests.test_boss_playwright_delivery import JOB_URL, chat_html, detail_html, setup
from tests.test_playwright_runtime import chrome  # noqa: F401

from jobagent.application.managed_communication import execute_communication
from jobagent.drivers.playwright_runtime import PlaywrightRuntime
from jobagent.infra import state
from jobagent.infra.browser_work import BrowserWorkError


def request(platform, job, mode="prepare", material=None, number=1):
    return {"platform": platform, "job": job, "mode": mode, "material": material,
            "action_id": f"wfa_{number:032x}", "scope": "a" * 32}


def accept(events):
    def acknowledge(event):
        events.append(event)
        return True
    return acknowledge


@pytest.mark.parametrize("opening", ["redirect", "relationship", "default_notice"])
def test_boss_workbench_verifies_the_recipient_and_exact_greeting(chrome, monkeypatch, tmp_path, opening):
    job = {"id": "fixture-job", "url": JOB_URL, "title": "数据产品经理", "company": "合成测试公司",
           "cloud_greeting": "已确认的完整招呼"}
    events = []
    with PlaywrightRuntime(chrome) as runtime:
        setup(runtime, monkeypatch, tmp_path, detail=detail_html(open_confirmation=opening),
              chat=chat_html(require_open_confirmation=opening != "redirect"))
        material = execute_communication(request("boss", job), runtime, accept(events))["managed_delivery"]
        assert material["recruiter_name"] == "招聘者甲" and material["start_conversation"] is True
        assert not events
        send = request("boss", job, "send", material, number=2)
        with pytest.raises(BrowserWorkError, match="recipient or materials changed"):
            execute_communication({**send, "material": {**material, "recruiter_id": "other"}}, runtime, accept(events))
        assert not events and not runtime.page.evaluate("localStorage.opens")
        assert execute_communication(send, runtime, lambda _: False)["outcome"] == "send_not_acknowledged"
        assert not runtime.page.evaluate("localStorage.opens")
        result = execute_communication(send, runtime, accept(events))
        assert result["outcome"] == "verified"
        exact, = result["observations"]
        assert exact["outgoing_text"] == job["cloud_greeting"] and exact["message_id"] == "new-message-1"
        assert exact["recruiter_id"] == material["recruiter_id"]
        assert len(events) == 1 and events[0]["material"] == material
        result = execute_communication({**send, "mode": "reconcile"}, runtime, accept(events))
        assert result["outcome"] == "verified"
        assert len(events) == 1 and runtime.page.evaluate("[+localStorage.opens, window.sends]", isolated_context=False) == [1, 1]


LIEPIN_URL = "https://www.liepin.com/job/12345678.shtml"
LIEPIN_HEADER = """<meta charset=utf-8>
<span class=header-quick-menu-username>合成账号</span>
<a href="https://c.liepin.com/cv/fixture">我的简历</a>"""
LIEPIN_DETAIL = LIEPIN_HEADER + """
<main><content><div class=company-container><span class=company-name>合成测试公司</span></div></content></main>
<div class=job-apply-container><h1 class=job-title>数据产品经理</h1></div>
<button data-tlg-elem-id=c_pc_job_detail_chat_btn data-jobid=12345678 id=open>发起沟通</button>
<script>
document.querySelector('#open').onclick = () => {
  sessionStorage.opens = Number(sessionStorage.opens || 0) + 1;
  document.body.insertAdjacentHTML('beforeend', `<div class="im-ui-chat-container">
    <div>招聘人甲 · 数据产品经理</div>
    <button aria-label="work" onclick="window.open('https://www.liepin.com/job/12345678.shtml')">岗位</button>
    <textarea class="im-ui-textarea"></textarea><button class=action-resume>发简历</button>
    <button class=im-ui-basic-send-btn>发送</button></div>`);
  const chat = document.querySelector('.im-ui-chat-container');
  chat.querySelector('.action-resume').onclick = () => {
    document.body.insertAdjacentHTML('beforeend', `<div role=dialog>在线简历 · 选择附件简历
      <label><input type=radio name=resume value=A checked><p>附件 A.pdf</p><p>2026-12-01 12:00 上传</p></label>
      <label><input type=radio name=resume value=B><p>附件 B.pdf</p><p>2026-12-03 13:00 上传</p></label>
      <button aria-label=Close onclick="this.closest('[role=dialog]').remove()">返回</button>
      <button id=submit>立即投递</button></div>`);
    document.querySelector('#submit').onclick = () => {
      sessionStorage.resumes = Number(sessionStorage.resumes || 0) + 1;
      sessionStorage.attachment = document.querySelector('input[name=resume]:checked').value;
      chat.insertAdjacentHTML('beforeend', `<div class=im-ui-message-item-send>
        <div class=im-ui-send-attachment-card>在线简历 · 附件简历</div><span class=im-ui-message-read-status>未读</span></div>`);
      document.querySelector('[role=dialog]').remove();
    };
  };
  chat.querySelector('.im-ui-basic-send-btn').onclick = () => {
    sessionStorage.greetings = Number(sessionStorage.greetings || 0) + 1;
    chat.insertAdjacentHTML('beforeend', `<div class=im-ui-message-item-send><div class="im-ui-txt send"><div class=text></div></div>
      <span class=im-ui-message-read-status>未读</span></div>`);
    chat.querySelector('.im-ui-message-item-send:last-child .text').innerText = chat.querySelector('textarea').value;
    chat.querySelector('textarea').value = '';
  };
};
</script>"""


def test_liepin_workbench_separately_authorizes_contact_and_exact_attachment(chrome, monkeypatch, tmp_path):
    monkeypatch.setattr(state, "STATE_DIR", tmp_path / "managed-state")
    monkeypatch.setattr("jobagent.application.playwright_work.pace", lambda *_: None)
    job = {"id": "12345678", "url": LIEPIN_URL, "title": "数据产品经理", "company": "合成测试公司",
           "salary": "", "area": "", "cloud_greeting": "这个岗位的完整招呼"}
    pages = {LIEPIN_URL: LIEPIN_DETAIL, "https://c.liepin.com/job/record/apply": LIEPIN_HEADER + "<p>我的投递 0</p>",
             "https://c.liepin.com/cv/fixture": LIEPIN_HEADER + '<div class="headerSelect--test"><span>在线简历甲</span></div>'}
    events = []
    with PlaywrightRuntime(chrome) as runtime:
        runtime.context.route("**/*", lambda route: route.fulfill(content_type="text/html", body=pages.get(route.request.url, "")))
        first = execute_communication(request("liepin", job), runtime, accept(events))["managed_delivery"]
        assert first["stage"] == "contact" and not events and not runtime.page.evaluate("sessionStorage.opens")
        opening = request("liepin", job, "send", first, number=2)
        assert execute_communication(opening, runtime, lambda _: False)["outcome"] == "send_not_acknowledged"
        assert not runtime.page.evaluate("sessionStorage.opens")
        assert execute_communication(opening, runtime, accept(events))["outcome"] == "contact_opened"
        assert runtime.page.evaluate("[+sessionStorage.opens, sessionStorage.resumes, sessionStorage.greetings]") == [1, None, None]
        prepared = execute_communication(request("liepin", job, number=3), runtime, accept(events))["managed_delivery"]
        assert prepared["stage"] == "application" and prepared["resume_reference"] == "在线简历甲"
        assert len(prepared["attachment_options"]) == 2 and len(events) == 1
        selected = prepared["attachment_options"][1]["reference"]
        application = request("liepin", job, "send", {**prepared, "attachment_reference": selected}, number=4)
        result = execute_communication(application, runtime, accept(events))
        assert result["outcome"] == "verified"
        resume, greeting = result["observations"]
        assert resume["attachment_reference"] == selected and resume["resume_state"] == "sent"
        assert greeting["outgoing_text"] == job["cloud_greeting"] and greeting["message_state"] == "sent"
        assert len(events) == 2
        result = execute_communication({**application, "mode": "reconcile"}, runtime, accept(events))
        assert result["outcome"] == "verified" and len(events) == 2
        assert runtime.page.evaluate("[+sessionStorage.opens, +sessionStorage.resumes, +sessionStorage.greetings, sessionStorage.attachment]") == [1, 1, 1, "B"]
