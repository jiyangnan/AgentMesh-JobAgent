"""Use the logged-in page's existing client for two read-only Boss endpoints.

This keeps the site's normal request/session handling in the page. It neither
exports credentials nor implements or replaces its verification mechanisms.
"""
from __future__ import annotations

import json
import time
from urllib.parse import urlsplit

_PATHS = frozenset({"/wapi/zpgeek/search/joblist.json", "/wapi/zpgeek/job/detail.json"})
_WORKBENCH_JOBS_URL = "https://www.zhipin.com/web/geek/jobs"
_PAGE_WAIT_SECONDS = 25
_VERIFICATION_PAGE = r"""() => {
      const text=(document.body?.innerText || '').slice(0,8000);
      const visibleVerificationFrame=[...document.querySelectorAll('iframe')].some(frame=>
        /captcha|verify|geetest/i.test(frame.src) && frame.getClientRects().length>0);
      return /\/safe-validate|\/captcha|\/verify/.test(location.pathname)
        || /安全验证|请完成验证|拖动滑块/.test(text) || visibleVerificationFrame;
    }"""
_PAGE_CLIENT = r"""() => {
      const chunks = window.webpackChunkgeek;
      if (!Array.isArray(chunks)) return null;
      const cacheKey = Symbol.for('jobagent.ro.client');
      const cached = chunks[cacheKey];
      if (typeof cached?.get === 'function' && cached.interceptors?.request && cached.interceptors?.response) {
        return cached;
      }
      let loader;
      chunks.push([['jobagent_readonly_'+crypto.randomUUID()],{},r=>loader=r]);
      chunks.pop();
      if (!loader?.m) return null;
      const matches = Object.entries(loader.m).filter(([,factory])=>{
        const source=String(factory);
        return source.includes('X-Requested-With') && source.includes('zp_token')
          && source.includes('interceptors.request.use');
      });
      const clients=[...new Set(matches.flatMap(([id])=>Object.values(loader(id))).filter(value=>
        typeof value?.get==='function' && value.interceptors?.request && value.interceptors?.response))];
      if (clients.length === 1) {
        try { Object.defineProperty(chunks, cacheKey, { value: clients[0], configurable: true }); } catch {}
        return clients[0];
      }
      return null;
    }"""
_LOGIN_PAGE = r"""() => {
      const loginSelector = '.sign-content, .login-dialog, .passport-login-container, .dialog-wrap .sign-form';
      const loginTextRe = /扫码登录|密码登录|短信登录|验证码登录|手机号登录|登录\/注册|注册登录|请在App端确认登录/;
      const hasVisibleLoginPanel = [...document.querySelectorAll(loginSelector)].some(panel =>
        panel.getClientRects().length && getComputedStyle(panel).visibility === 'visible'
        && loginTextRe.test(panel.innerText || ''));
      if (hasVisibleLoginPanel) return true;
      if (/^\/web\/user\/?$/.test(location.pathname)) {
        const pageText = (document.title || '') + '\n' + (document.body?.innerText || '').slice(0, 1200);
        return loginTextRe.test(pageText);
      }
      const headerLoginBtn = [...document.querySelectorAll('a.header-login-btn, .header-login-btn, .user-nav a[href*="/web/user"]')].some(el =>
        el.getClientRects().length && getComputedStyle(el).visibility === 'visible'
        && /登录|注册/.test(el.innerText || el.textContent || ''));
      const hasAuthAvatar = !![...document.querySelectorAll('.nav-figure, a[ka="header-username"], .user-nav .nav-figure')].find(el =>
        el.getClientRects().length && getComputedStyle(el).visibility === 'visible');
      return headerLoginBtn && !hasAuthAvatar;
    }"""
_PAGE_STATE = r"""(() => {
      if (location.origin !== 'https://www.zhipin.com')
        return location.origin === 'null' ? 'loading' : 'wrong_origin';
      if (VERIFY_PAGE()) return 'verification';
      if (!['interactive', 'complete'].includes(document.readyState)) return 'loading';
      if (LOGIN_PAGE()) return 'login';
      if (/^\/web\/user\/?$/.test(location.pathname)) return 'loading';
      if (location.pathname.replace(/\/$/, '') !== '/web/geek/jobs') return 'other_boss_page';
      try { return PAGE_CLIENT() ? 'ready' : 'client_unavailable'; }
      catch (_) { return 'client_unavailable'; }
    })()""".replace("VERIFY_PAGE", f"({_VERIFICATION_PAGE})").replace("LOGIN_PAGE", f"({_LOGIN_PAGE})").replace("PAGE_CLIENT", f"({_PAGE_CLIENT})")


def workbench_page_state(cdp, *, timeout=2):
    result = cdp.evaluate(_PAGE_STATE, timeout=timeout, strict_deadline=True)
    observation = result.get("result") if isinstance(result, dict) else None
    return observation.get("value") if isinstance(observation, dict) else None


def wait_for_workbench_page(cdp):
    """Prepare the bound official jobs page before consuming a guarded request."""
    from jobagent.platforms.discovery import CollectionError

    deadline = time.monotonic() + _PAGE_WAIT_SECONDS
    navigated = False
    code = "boss_read_origin_mismatch"
    while (remaining := deadline - time.monotonic()) > 0:
        try:
            state = workbench_page_state(cdp, timeout=min(remaining, 2))
        except RuntimeError:
            # The page can replace its execution context during navigation.
            state = None
        if state == "ready":
            return
        if state == "login":
            raise CollectionError("boss_login_required", "BOSS requires login",
                user_prompt="请在 Workbench 打开的 BOSS 直聘页面登录，然后继续原搜索。")
        if state == "verification":
            raise CollectionError("boss_verification_required", "BOSS requires page verification",
                details={"requires_user_action": True, "retryable": False,
                         "request_preserved": True, "automatic_retry_allowed": False})
        if state == "wrong_origin":
            code = "boss_read_origin_mismatch"
            break
        if state in {"other_boss_page", "client_unavailable"}:
            code = "boss_page_client_unavailable"
        if state == "other_boss_page" and not navigated and (remaining := deadline - time.monotonic()) > 0:
            navigated = True
            try:
                cdp.send("Page.navigate", {"url": _WORKBENCH_JOBS_URL},
                         timeout=min(remaining, 2), strict_deadline=True)
            except RuntimeError:
                # A dispatched navigation can still finish after a lost acknowledgement.
                pass
        time.sleep(max(0, min(0.2, deadline - time.monotonic())))
    raise CollectionError(code, "The selected BOSS jobs page is not ready",
        details={"retryable": False, "request_preserved": True, "automatic_retry_allowed": False})


def request_json(cdp, url):
    from jobagent.platforms.discovery import CollectionError
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc != "www.zhipin.com" or parsed.path not in _PATHS:
        raise ValueError("Only Boss listing and detail GET requests are supported")
    script = r"""(async () => {
      const target = new URL(READ_URL);
      if (location.origin !== target.origin) return {readerError:'boss_read_origin_mismatch'};
      if (VERIFY_PAGE()) return {readerError:'boss_verification_required'};
      if (LOGIN_PAGE()) return {readerError:'boss_login_required'};
      // Resolve the already-loaded request client by its interface, not a
      // build-specific module number. Ambiguity stops collection.
      const client = PAGE_CLIENT();
      if (!client) return {readerError:'boss_page_client_unavailable'};
      try {
        const result=await client.get(target.pathname, {
          // Do not let session recovery replay this read inside the site client.
          params:Object.fromEntries(target.searchParams), isLoading:false, timeout:8000, retryCount:1});
        if (!result || typeof result!=='object' || JSON.stringify(result).length>2097152)
          return {readerError:'boss_read_response_invalid'};
        if (result.code !== 0) {
          if (VERIFY_PAGE()) return {readerError:'boss_verification_required'};
          if (LOGIN_PAGE()) return {readerError:'boss_login_required'};
        }
        return result;
      } catch (_) { return {readerError:'boss_read_transport_failed'}; }
    })()""".replace("READ_URL", json.dumps(url)).replace("VERIFY_PAGE", f"({_VERIFICATION_PAGE})").replace(
        "LOGIN_PAGE", f"({_LOGIN_PAGE})").replace("PAGE_CLIENT", f"({_PAGE_CLIENT})")
    try:
        result = cdp.evaluate(script, await_promise=True, timeout=12)
    except Exception as exc:
        raise CollectionError("boss_read_transport_failed", "Boss read did not complete; preserve the request",
            details={"retryable": False, "request_preserved": True, "automatic_retry_allowed": False}) from exc
    value = result.get("result", {}).get("value") if isinstance(result, dict) else None
    if not isinstance(value, dict) or value.get("readerError"):
        code = value.get("readerError") if isinstance(value, dict) else "boss_read_response_invalid"
        if code == "boss_login_required":
            raise CollectionError("boss_login_required", "BOSS requires login",
                user_prompt="请在 Workbench 打开的 BOSS 直聘页面登录，然后继续原搜索。")
        raise CollectionError(code, "Boss background reader needs recovery; browser and task are preserved",
            details={"retryable": False, "request_preserved": True, "automatic_retry_allowed": False})
    if value.get("code") != 0:
        message = str(value.get("message") or value.get("zpMessage") or "").lower()
        if any(marker in message for marker in ("登录", "login")):
            raise CollectionError("boss_login_required", "BOSS requires login",
                user_prompt="请在 Workbench 打开的 BOSS 直聘页面登录，然后继续原搜索。")
        if any(marker in message for marker in ("安全验证", "请完成验证", "拖动滑块", "验证码", "verify")):
            raise CollectionError("boss_verification_required", "BOSS requires page verification",
                details={"upstream_code": value.get("code"), "requires_user_action": True,
                         "retryable": False, "request_preserved": True, "automatic_retry_allowed": False})
        code = "boss_detail_request_rejected" if parsed.path.endswith("/detail.json") else "boss_list_request_rejected"
        raise CollectionError(code, "Boss rejected the read; collection has stopped",
            details={"upstream_code": value.get("code"), "retryable": False,
                     "request_preserved": True, "automatic_retry_allowed": False})
    return value
