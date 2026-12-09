"""Job-bound BOSS and Liepin actions for the Workbench browser worker."""

import re
from datetime import UTC, datetime
from urllib.parse import urlsplit

from patchright.sync_api import Error as BrowserError

from jobagent.application.native_liepin_identity import anchor_from, validate
from jobagent.infra.browser_work import BrowserWorkError
from jobagent.platforms.boss.playwright_delivery import BossDelivery
from jobagent.platforms.liepin.playwright_delivery import LiepinDelivery
from jobagent.platforms.message_contract import validate_personalized_message


def _validate_job(platform, job):
    extra = {"area", "salary"} if platform == "liepin" else set()
    required = {"id", "title", "company", "url", "cloud_greeting"}
    if (set(job) != required | extra
            or any(not isinstance(value, str) or len(value) > 2000 for value in job.values())
            or any(not job[key].strip() for key in required)):
        raise ValueError("invalid_communication_delivery_job")
    route = re.fullmatch(r"/job_detail/([A-Za-z0-9_-]+)\.html" if platform == "boss"
                         else r"/(?:job|a)/(\d+)\.shtml", urlsplit(job["url"]).path)
    parsed = urlsplit(job["url"])
    if (parsed.scheme != "https" or parsed.netloc != ("www.zhipin.com" if platform == "boss" else "www.liepin.com")
            or not route or route[1] != job["id"]):
        raise ValueError("invalid_communication_delivery_route")
    contract = validate_personalized_message(platform, job["cloud_greeting"])
    if not contract["ok"]:
        raise BrowserWorkError(contract["error"], "A valid signed greeting is required.")


def _work(request, runtime, action, **task):
    identifier = f"{request['action_id']}-{action}"
    return {
        "binding": {"platform": request["platform"], "job_id": request["job"]["id"], "account_ref": request["scope"],
                    "round_id": request["scope"], "session_id": runtime.session["id"]},
        "work_id": identifier, "nonce": identifier, "action": action,
        "side_effect": action in {"open_communication", "submit_resume", "send_greeting"},
        "state": "unresolved" if request["mode"] == "reconcile" else "ready",
        "task": {"job": request["job"], **task},
    }


def _facts(adapter, work, *, may_act=False):
    result = adapter.execute(work, may_act=may_act)
    if result["outcome"] != "success":
        reason = result["evidence"].get("reconciliation_error") or result["outcome"]
        raise BrowserWorkError(reason, "The approved action could not be verified.")
    return result["evidence"]


def _observation(facts, kind, fields=()):
    keys = ("source", "observation", "job_id", "job_url", "account_label")
    return {**{key: facts[key] for key in (*keys, *fields)}, "receipt_kind": kind,
            "observed_at": datetime.now(UTC).isoformat(), "receipt_checked": True}


def _prepared(request, material):
    return {"outcome": "prepared", "job_url": request["job"]["url"], "managed_delivery": material}


def _permit(request, observed, acknowledge):
    if observed != request["material"]:
        raise BrowserWorkError("managed_delivery_material_changed", "The platform account, recipient or materials changed.")
    return acknowledge({"type": "send_started", "action_id": request["action_id"],
                        "job_url": request["job"]["url"], "material": observed})


def _boss(request, runtime, acknowledge):
    material = request["material"]
    send = request["mode"] == "send"
    adapter = BossDelivery(runtime)
    if request["mode"] != "reconcile":
        inspect = _work(request, runtime, "inspect_delivery")
        adapter.prepare(inspect)
        if adapter.unavailable:
            return {"outcome": "stopped", "reason": "boss_job_unavailable"}
        facts = _facts(adapter, inspect)
        if facts["message_state"] == "delivered":
            return {"outcome": "prior_application"}
        if facts["message_state"] != "not_sent":
            return {"outcome": "stopped", "reason": "boss_greeting_pending"}
        observed = {"preparation_id": material["preparation_id"] if send else request["action_id"],
                    **{key: facts[key] for key in ("account_label", "recruiter_name", "recruiter_id")},
                    "start_conversation": facts["communication_state"] == "not_open"}
        if not send:
            return _prepared(request, observed)
        anchor = {key: observed[key] for key in ("recruiter_name", "recruiter_id")}
        if observed["start_conversation"]:
            opening = _work(request, runtime, "open_communication", boss_recruiter_identity=anchor)
            # Check that the visible control still belongs to the approved recruiter.
            adapter.prepare(opening)
            if (adapter.friend or adapter.unavailable or
                    any(adapter.identity.get(key) != value for key, value in anchor.items())):
                raise BrowserWorkError("boss_recipient_unverified", "The observed communication control changed.")
            if not _permit(request, observed, acknowledge):
                return {"outcome": "send_not_acknowledged"}
            _facts(adapter, opening, may_act=True)
        else:
            greeting = _work(request, runtime, "send_greeting", boss_recruiter_identity=anchor)
            adapter.prepare(greeting)
            if not _permit(request, observed, acknowledge):
                return {"outcome": "send_not_acknowledged"}
    anchor = {key: material[key] for key in ("recruiter_name", "recruiter_id")}
    greeting = _work(request, runtime, "send_greeting", boss_recruiter_identity=anchor)
    adapter.prepare(greeting)
    facts = _facts(adapter, greeting, may_act=send)
    # Opening the chat may send a default. Only a new acknowledged message from
    # the signed greeting action proves this Workbench delivery.
    if not facts.get("message_id"):
        return {"outcome": "unresolved"}
    return {"outcome": "verified", "observations": [_observation(facts, "acknowledged_greeting",
        ("recruiter_name", "recruiter_id", "conversation_job_verified", "message_state", "message_id", "outgoing_text"))]}


def _liepin_preparation(request, runtime, adapter):
    inspect = _work(request, runtime, "inspect_delivery")
    adapter.prepare(inspect)
    facts = _facts(adapter, inspect)
    material = {"preparation_id": request["action_id"], "account_label": facts["account_label"],
                "resume_reference": facts["resume_reference"], "stage": "contact"}
    if (headhunter := anchor_from(facts)) is not None:
        material["headhunter"] = headhunter
    if facts["communication_state"] == "not_open":
        adapter._chat_control(request["job"]["id"])
        return material
    conversation = adapter._conversation(inspect)
    if conversation["message_state"] != "not_sent":
        raise BrowserWorkError("liepin_greeting_precondition_unknown", "Resolve the existing greeting before starting a delivery.")
    preparation = _work(request, runtime, "prepare_resume", anonymous_recruiter_identity=material.get("headhunter"))
    chooser, choice = adapter._resume_dialog(preparation, may_open=True)
    adapter.close_resume_chooser(chooser)
    return {**material, "stage": "application", "attachment_options": choice["attachment_options"]}


def _liepin(request, runtime, acknowledge):
    material = request["material"]
    mode = request["mode"]
    adapter = LiepinDelivery(runtime, managed_attachment_options=(material or {}).get("attachment_options", []))
    if mode in {"prepare", "send"}:
        try:
            observed = _liepin_preparation(request, runtime, adapter)
        except BrowserWorkError as error:
            if error.payload["error"] == "liepin_previous_application":
                return {"outcome": "prior_application"}
            raise
        if mode == "prepare":
            return _prepared(request, observed)
        observed["preparation_id"] = material["preparation_id"]
        if "attachment_reference" in material:
            observed["attachment_reference"] = material["attachment_reference"]
        if observed != material:
            raise BrowserWorkError("managed_delivery_material_changed", "The observed platform account or materials changed.")

    headhunter = material.get("headhunter")
    if material["stage"] == "contact":
        opening = _work(request, runtime, "open_communication", anonymous_recruiter_identity=headhunter)
        adapter.prepare(opening)
        if mode == "send" and not _permit(request, observed, acknowledge):
            return {"outcome": "send_not_acknowledged"}
        facts = _facts(adapter, opening, may_act=mode == "send")
        validate(opening, facts)
        return {"outcome": "contact_opened", "observations": [
            _observation(facts, "job_conversation", ("conversation_job_verified",))]}

    resume = _work(request, runtime, "submit_resume", anonymous_recruiter_identity=headhunter,
                   resume_reference=material["resume_reference"], attachment_reference=material["attachment_reference"],
                   submission_mode="online_and_attachment")
    adapter.prepare(resume)
    if mode == "send" and not _permit(request, observed, acknowledge):
        return {"outcome": "send_not_acknowledged"}
    facts = _facts(adapter, resume, may_act=mode == "send")
    validate(resume, facts)
    fields = ("resume_state", "resume_reference", "attachment_reference", "attachment_selection_verified")
    if facts["receipt_kind"] == "application_history":
        fields += ("history_record",)
    resume_receipt = _observation(facts, facts["receipt_kind"], fields)

    greeting = _work(request, runtime, "send_greeting", anonymous_recruiter_identity=headhunter)
    try:
        adapter.prepare(greeting)
        conversation = adapter._conversation(greeting)
        if (not conversation["conversation_job_verified"]
                or (mode == "send" and conversation["message_state"] != "not_sent")):
            return {"outcome": "partial", "observations": [resume_receipt]}
        facts = _facts(adapter, greeting, may_act=mode == "send")
        validate(greeting, facts)
    except (BrowserWorkError, BrowserError):
        return {"outcome": "partial", "observations": [resume_receipt]}
    greeting_receipt = _observation(facts, "acknowledged_greeting",
                                   ("conversation_job_verified", "message_state", "outgoing_text"))
    return {"outcome": "verified", "observations": [resume_receipt, greeting_receipt]}


def execute_communication(request, runtime, acknowledge):
    platform = request["platform"]
    _validate_job(platform, request["job"])
    material = request["material"]
    if request["mode"] == "prepare":
        if material is not None:
            raise ValueError("unexpected_delivery_material")
    else:
        runtime.session["accounts"] = {platform: material["account_label"]}
    return (_boss if platform == "boss" else _liepin)(request, runtime, acknowledge)
