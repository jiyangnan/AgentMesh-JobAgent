"""Liepin DOM selectors and snapshot extraction script."""

from __future__ import annotations

import json

from .city_resolver import BUNDLED_CITY_CODES

LIEPIN_SELECTOR_VERSION = "2026-12-09.0"

LIEPIN_CARD_SELECTORS: tuple[str, ...] = (
    "[data-job-id]",
    "[data-nick]",
    ".jobCardPcContainer",
    ".job-card-pc-container",
    ".job-card",
    ".sojob-item-main",
    "li",
)

LIEPIN_SEARCH_IDENTITY_JS = r"""
      const liepinDetailLinks = 'a[href*="/job/"], a[href*="/a/"]';
      const liepinSplitCard = '.job-card-pc-container.search-job-card';
      function liepinJobIdentity(card) {
        const redesigned = card.classList?.contains('search-job-card')
          && card.classList.contains('job-card-pc-container');
        const link = card.tagName === 'A' ? card : card.querySelector(liepinDetailLinks);
        let href = link?.getAttribute('href');
        if (!href && redesigned && card.getClientRects().length) {
          // The split results view uses div cards. Its own bound record
          // supplies the public link, including the enterprise/headhunter route.
          const binding = Object.getOwnPropertyNames(card).find(k => k.startsWith('__reactInternalInstance$'));
          const owner = binding && Object.getOwnPropertyDescriptor(card, binding)?.value?.return;
          href = owner?.memoizedProps?.item?.card?.job?.link;
        }
        if (typeof href !== 'string' || !href) return null;
        try {
          const url = new URL(href, location.origin);
          if (url.origin !== 'https://www.liepin.com' || url.username || url.password) return null;
          const route = url.pathname.match(/^\/(?:job|a)\/([A-Za-z0-9_-]+)\.shtml$/);
          return route ? {url:url.href, id:route[1], link, redesigned} : null;
        } catch (error) { return null; }
      }
      function liepinJobLinkCount() {
        const elements = document.querySelectorAll(liepinDetailLinks + ', ' + liepinSplitCard);
        const ids = [...elements].map(el => liepinJobIdentity(el)?.url).filter(Boolean);
        return new Set(ids).size;
      }
      function liepinHasCardContainers() {
        return document.querySelectorAll(
          '.jobCardPcContainer, .job-card-pc-container, .job-card, .sojob-item-main'
        ).length > 0;
      }
"""


def build_liepin_search_observation_script() -> str:
    """Read the official search page's rendered results without interacting."""
    return r"""
    (function(){
      __LIEPIN_SEARCH_IDENTITY__
      const body = document.body ? (document.body.innerText || document.body.textContent || '') : '';
      const jobLinkCount = liepinJobLinkCount();
      return JSON.stringify({
        url: location.href || '',
        title: document.title || '',
        readyState: document.readyState || '',
        jobLinkCount,
        noResults: !jobLinkCount && !liepinHasCardContainers()
          && /非常抱歉[\s\S]{0,40}(暂时没有|暂无).*职位/.test(body),
        loginRequired: /登录|注册/.test((document.title || '') + '\n' + body.slice(0, 160))
      });
    })()
    """.replace("__LIEPIN_SEARCH_IDENTITY__", LIEPIN_SEARCH_IDENTITY_JS)


def build_liepin_city_controls_script() -> str:
    """Read current search controls; an SEO city heading is not a filter."""
    return r"""
    (function(){
      const normalize = value => String(value || '').trim().replace(/市$/, '');
      const dq = document.querySelector('input[name="dq"]');
      const body = String(document.body && document.body.innerText || '');
      // Modern pages render the chosen filters and subscription scope instead
      // of the old dq input. Require both visible pieces before using a URL code.
      const selection = body.match(/已选条件[：:]\s*([\s\S]*?)清空筛选条件/);
      const subscription = body.match(/订阅\s*「([^」\n]+)」/);
      const scope = subscription ? subscription[1].trim() : '';
      const split = scope.lastIndexOf('·');
      const subscriptionCity = split >= 0 ? normalize(scope.slice(split + 1)) : '';
      const subscriptionQuery = split >= 0 ? scope.slice(0, split).trim() : '';
      const selected = selection ? selection[1].trim().split(/\s+/).map(normalize) : [];
      const modernSelected = Boolean(subscriptionCity && selected.includes(subscriptionCity));
      const visible = el => {
        const style = window.getComputedStyle(el);
        const rect = el.getBoundingClientRect();
        return style.display !== 'none' && style.visibility !== 'hidden'
          && Number(style.opacity || 1) > 0 && rect.width > 0 && rect.height > 0;
      };
      const cityPills = [...document.querySelectorAll('.search-jobs-redesign-filter button.city-pill')]
        .filter(visible);
      const splitCity = cityPills.length === 1 ? normalize(cityPills[0].innerText) : '';
      const cityCodes = __BUNDLED_CITY_CODES__;
      let urlCode = '';
      let splitCode = '';
      try {
        const params = new URL(location.href).searchParams;
        const city = params.get('city') || '';
        const area = params.get('dq') || '';
        if (modernSelected && /^\d+$/.test(city) && city === area
            && params.get('key') === subscriptionQuery) urlCode = city;
        if (splitCity && /^\d+$/.test(city) && city === area && cityCodes[splitCity] === city
            && ['city', 'dq', 'key'].every(key => params.getAll(key).length === 1)) {
          const inputs = [...document.querySelectorAll('input[type="text"][placeholder="搜索职位、公司"]')]
            .filter(visible);
          const query = inputs.length === 1 ? inputs[0].value.trim() : '';
          if (query && params.get('key') === query) splitCode = city;
        }
      } catch (error) {}
      const oldCity = normalize(dq && dq.getAttribute('data-name'))
        || (modernSelected ? subscriptionCity : '');
      const oldCode = String(dq && (dq.value || dq.getAttribute('value')) || '').trim() || urlCode;
      // A partially present legacy filter may disagree with the visible split view.
      const useSplitFilter = Boolean(splitCode && !dq && !selection && !subscription);
      return {
        controlCity: oldCity || (useSplitFilter ? splitCity : ''),
        controlCode: oldCode || (useSplitFilter ? splitCode : ''),
        visibleCity: subscriptionCity,
        subscriptionQuery,
        cityFilterConflict: Boolean((selection && subscriptionCity && !modernSelected)
          || cityPills.length > 1 || (splitCity && oldCity && splitCity !== oldCity)
          || (splitCode && oldCode && splitCode !== oldCode))
      };
    })()
    """.replace("__BUNDLED_CITY_CODES__", json.dumps(BUNDLED_CITY_CODES, ensure_ascii=False))


def build_liepin_snapshot_script(limit: int = 20) -> str:
    """Return JavaScript that extracts visible Liepin job-card candidates."""
    selectors = ", ".join(LIEPIN_CARD_SELECTORS)
    return f"""
    (function(){{
      const limit = {int(limit)};
      const selectorVersion = '{LIEPIN_SELECTOR_VERSION}';
      const cardSelectors = {selectors!r};
      {LIEPIN_SEARCH_IDENTITY_JS}
      // Prefer complete cards so company/recruiter siblings are retained. Some
      // older layouts expose only a title link inside a list item.
      const candidates = Array.from(new Set([
        ...document.querySelectorAll(cardSelectors),
        ...Array.from(document.querySelectorAll(liepinDetailLinks)).map(link =>
          link.closest(cardSelectors) || link)
      ]));
      const title = document.title || '';
      const href = location.href || '';
      const bodyText = (document.body && (document.body.innerText || document.body.textContent) || '').trim();
      let verificationRequired = false;
      try {{
        const currentUrl = new URL(href);
        verificationRequired = currentUrl.protocol === 'https:'
          && currentUrl.hostname === 'safe.liepin.com'
          && !currentUrl.username && !currentUrl.password
          && (!currentUrl.port || currentUrl.port === '443');
      }} catch (error) {{ verificationRequired = false; }}
      const loginPromptPresent = /登录|验证码|扫码/.test(title + '\\n' + bodyText.slice(0, 500));
      const loginRequired = /\\/login|passport|account/.test(href) || /登录|账号|passport/i.test(title);
      const seen = new Set();
      const cards = [];
      const resultCardCount = liepinJobLinkCount();
      const cityControls = {build_liepin_city_controls_script()};
      function visible(el) {{
        if (!el) return false;
        const style = window.getComputedStyle(el);
        const rect = el.getBoundingClientRect();
        return style.display !== 'none'
          && style.visibility !== 'hidden'
          && Number(style.opacity || 1) > 0
          && rect.width > 0
          && rect.height > 0;
      }}
      const noResults = resultCardCount === 0 && !liepinHasCardContainers()
        && /暂无相关职位|暂时没有合适|没有找到相关职位|未找到相关职位/.test(bodyText.slice(0, 3000));
      const paginationRoots = Array.from(document.querySelectorAll(
        '.ant-pagination, .pagination, .pager, [class*="pagination"]'
      )).filter(visible);
      const nextControls = Array.from(new Set(paginationRoots.flatMap(root =>
        Array.from(root.querySelectorAll(
          '.ant-pagination-next, .next, [rel="next"], [aria-label="下一页"], [title="下一页"]'
        )).filter(visible)
      )));
      const disabled = el => el.disabled === true
        || el.getAttribute('aria-disabled') === 'true'
        || /(?:^|[\\s-])disabled(?:$|[\\s-])/.test(String(el.className || ''))
        || Array.from(el.querySelectorAll('[disabled], [aria-disabled="true"]')).some(child =>
          child.disabled === true || child.getAttribute('aria-disabled') === 'true');
      const activePages = Array.from(new Set(paginationRoots.flatMap(root =>
        Array.from(root.querySelectorAll(
          '.ant-pagination-item-active, [aria-current="page"], .active, .current'
        )).filter(visible).map(el => String(el.innerText || el.textContent || '').trim())
          .filter(value => /^[1-9]\\d*$/.test(value)).map(Number)
      )));
      const paginationEvidence = {{
        source: 'visible_pagination',
        currentPage: activePages.length === 1 ? activePages[0] : null,
        nextControlPresent: nextControls.length > 0,
        nextDisabled: nextControls.length > 0 && nextControls.every(disabled),
        nextEnabled: nextControls.some(el => !disabled(el))
      }};
      const keyInput = Array.from(document.querySelectorAll(
        'input[name="key"], input[placeholder*="搜索职位"], input[placeholder*="搜职位"]'
      )).find(visible) || null;
      const locationMeta = document.querySelector('meta[name="location"]');
      const locationContent = locationMeta ? String(locationMeta.getAttribute('content') || '') : '';
      const metaCityMatch = locationContent.match(/(?:^|;)\\s*city=([^;]+)/);
      const titleCityMatch = title.match(/【?([\\u4e00-\\u9fa5]{{2,8}})(?:招聘|人才)/);
      let urlQuery = '';
      try {{ urlQuery = new URL(href).searchParams.get('key') || ''; }}
      catch (error) {{ urlQuery = ''; }}
      const rejected = {{
        emptyText: 0,
        weakSignal: 0,
        duplicate: 0,
        missingIdentity: 0
      }};
      function textOf(el) {{
        return (el && (el.innerText || el.textContent) || '').trim();
      }}
      function cleanLine(line) {{
        return String(line || '').replace(/[【】]/g, '').trim();
      }}
      function isNoiseLine(line) {{
        return !line
          || /急聘|广告|在线|分钟前|小时前|天前|招聘者活跃/.test(line)
          || /^(\\d+人以上|\\d+-\\d+人|\\d+人以下)$/.test(line);
      }}
      for (const el of candidates) {{
        if (cards.length >= limit) break;
        const text = textOf(el);
        if (!text || text.length < 8) {{
          rejected.emptyText += 1;
          continue;
        }}
        if (!/k|薪|年|经验|本科|大专|招聘|猎头|顾问|公司|AI|产品/i.test(text)) {{
          rejected.weakSignal += 1;
          continue;
        }}
        const {{url, id, link, redesigned}} = liepinJobIdentity(el) || {{}};
        if (!url && !id) {{
          rejected.missingIdentity += 1;
          continue;
        }}
        const dedupe = url;
        if (seen.has(dedupe)) {{
          rejected.duplicate += 1;
          continue;
        }}
        const lines = text.split('\\n').map(cleanLine).filter(Boolean);
        if (lines.length < 4) {{
          rejected.weakSignal += 1;
          continue;
        }}
        seen.add(dedupe);
        // Salary requires a complete amount/unit or explicit negotiable label.
        // A title containing SDK, 元宇宙 or 薪资 is not compensation evidence.
        const splitText = selector => redesigned ? textOf(el.querySelector(selector)) : '';
        const jobTitle = splitText('.search-job-card-name-text')
          || textOf(link).split('\\n').map(cleanLine).filter(Boolean)[0] || lines[0] || '';
        const salaryPattern = /^(?:\\d+(?:\\.\\d+)?(?:\\s*(?:k|w|千|万|元)?\\s*[-~至—–]\\s*\\d+(?:\\.\\d+)?)?\\s*(?:k|w|千|万|元)(?:\\s*\\/\\s*(?:月|年|天|日|小时))?(?:\\s*[·•×x]\\s*\\d+\\s*薪)?|(?:薪资)?面议)$/i;
        const salaryIndex = lines.findIndex(x => x !== jobTitle && salaryPattern.test(x));
        // City extraction (two strategies):
        //   1. Prefer the 【城市-区域】 bracketed pattern Liepin uses on job
        //      cards ("【沈阳-浑南区】", "【上海-黄浦区】", etc.) — this catches
        //      every Chinese city, not just a whitelist.
        //   2. Fall back to a major-city whitelist for cards without brackets.
        let cityIndex = -1;
        for (let i = 0; i < lines.length; i++) {{
          if (/^[【\\[]?[\\u4e00-\\u9fa5]{{2,8}}-[\\u4e00-\\u9fa5]{{2,8}}[】\\]]?$/.test(lines[i])) {{
            cityIndex = i; break;
          }}
        }}
        if (cityIndex < 0) {{
          cityIndex = lines.findIndex(x => /北京|上海|深圳|广州|杭州|成都|南京|苏州|武汉|西安|天津|重庆|大连|厦门|青岛|长沙|郑州|合肥|佛山|东莞|宁波|沈阳|乌鲁木齐|济南|哈尔滨|长春|昆明|南宁|福州|石家庄|太原|贵阳|兰州|海口|南昌|无锡|温州|珠海|中山|惠州/.test(x));
        }}
        const experienceIndex = lines.findIndex(x => /经验|年/.test(x));
        const degreeIndex = lines.findIndex(x => /本科|硕士|博士|大专|学历|统招/.test(x));
        const salary = splitText('.search-job-card-salary') || (salaryIndex >= 0 ? lines[salaryIndex] : '');
        const city = splitText('.search-job-card-location') || (cityIndex >= 0 ? lines[cityIndex] : '');
        const experience = experienceIndex >= 0 ? lines[experienceIndex] : '';
        const degree = degreeIndex >= 0 ? lines[degreeIndex] : '';
        const companyStart = Math.max(salaryIndex, experienceIndex, degreeIndex, cityIndex) + 1;
        const company = splitText('.search-job-card-comp-name') || lines.find((x, i) =>
          i >= companyStart
          && x !== lines[0]
          && x !== salary
          && x !== city
          && x !== experience
          && x !== degree
          && !isNoiseLine(x)
        ) || '';
        cards.push({{
          jobId: id,
          jobTitle,
          salary,
          companyName: company,
          cityName: city,
          workYear: experience,
          education: degree,
          jobUrl: url,
          rawText: text.slice(0, 1600)
        }});
      }}
      return JSON.stringify({{
        ok: true,
        url: href,
        title,
        selectorVersion,
        verificationRequired,
        paginationEvidence,
        loginRequired,
        loginPromptPresent,
        bodySnippet: bodyText.slice(0, 500),
        candidateCount: candidates.length,
        cardCount: cards.length,
        rejected,
        cityEvidence: {{
          url: href,
          ...cityControls,
          metaCity: metaCityMatch ? String(metaCityMatch[1] || '').trim().replace(/市$/, '') : '',
          titleCity: titleCityMatch ? String(titleCityMatch[1] || '').trim().replace(/市$/, '') : '',
          inputQuery: keyInput ? String(keyInput.value || keyInput.getAttribute('value') || keyInput.getAttribute('data-name') || '').trim() : '',
          urlQuery,
          jobCardCount: resultCardCount,
          noResults,
          resultSurface: resultCardCount > 0 || noResults
        }},
        cards
      }});
    }})()
    """
