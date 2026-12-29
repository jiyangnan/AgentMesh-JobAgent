# Project Instructions for Codex

## What This Project Is

This is the public Job Agent CLI repository in the AgentMesh ecosystem. It contains the local client, installer scripts, public docs, and agent onboarding. Cloud AI features use the public AgentMesh360 API with a user-provided API Key.

## Start Here

1. `README.md` for public product scope and user setup.
2. `docs/agent-onboarding.md` for the canonical agent-driven workflow.
3. `docs/client-upgrade-contract.md` before changing persisted state or upgrade behavior.
4. `skills/claude-code/SKILL.md` and `skills/openclaw-job-agent/SKILL.md` when updating skill distribution assets.
5. `pyproject.toml` for package metadata and CLI entry points.

## Repo Map

- `src/` - CLI implementation.
- `tests/` - tests for public client behavior.
- `scripts/` - public install and helper scripts.
- `skills/` - public agent skills.
- `docs/agent-onboarding.md` - canonical instructions agents should follow.
- `README.md` - public-facing product and usage guide.

## Common Commands

- Install dev deps: `python -m venv .venv && source .venv/bin/activate && pip install -e ".[dev]"`
- Run CLI locally: `jobagent --help`
- Doctor: `jobagent doctor env`
- Test: `pytest`

## Product Rules

### Collection and delivery use separate executors

- New and explicitly migrated rounds execute confirmed delivery with Job Agent's packaged Playwright-compatible runtime through `work run`. No Codex Computer Use or optional plugin is required. Legacy tasks retain their original executor until an explicitly authorized, eligible migration. Preserve actual previous results and never replay a delivery to change tools.

- Installation requests include the setup handoff. Read the final `onboarding_handoff` or run the read-only `jobagent onboarding` after every user-requested install/reinstall/update. Show the current user prompt with the account URL, how to return to the same Agent conversation after obtaining/configuring a Key, and what the Agent will do next. Never end with only installation/version success. Existing credentials require `jobagent doctor env`, not another Key; successful `init` also continues to doctor. Respect user-action and account-recovery boundaries. Install alone does not authorize paid analysis, a new round or delivery. See [installation handoff](docs/agent-onboarding.md#installation-to-account-handoff).

- New rounds use the CLI read-only CDP collector for `login`, `discover` and `browser diagnose`: default 30 unique candidates, optionally up to 1000, with cloud matching of the entire pool and no fixed recommendation count. Existing rounds retain their persisted executor; only an idle round can explicitly opt in with `round use-bulk-discovery --confirm`. Never rewrite in-flight work.
- Recommendations require full job descriptions. Boss reads share the dedicated profile's persistent request budget across rounds and processes. A rejection or visible verification stops collection without foreground fallback; `automatic_retry_allowed=false` overrides stale continuation commands. Preserve the original Discover and completed reads. Only an explicit user response after page recovery authorizes `browser resume-collection --platform boss --confirm`; elapsed cooldown alone does not authorize another request.
- An explicit engineering suspension (`collection_read_suspended`) remains blocked after page verification, cooldown or ordinary resume confirmation. Preserve the original request and completed descriptions pending technical review; do not restart live testing from a new state directory.
- After full preview and explicit user confirmation, new rounds use account-bound BrowserWork executed inside Job Agent through `work run`, in the same dedicated Chrome profile. The client verifies the real profile, account, exact job, approved content and observed receipt. It never launches a replacement profile during delivery; technical failures never justify resetting Keychain. Follow the returned executor and exact continuation.
- For a legacy native task only, use native Computer Use from the host's current callable tool documentation. Never invent a host API. Keep one bound Chrome window/profile and a small reusable task tab group; all real browser actions remain serial.
- For a legacy native task, a host that exposes an app reference without a stable window ID can use the returned `app_scoped_window` branch. This verifies the selected profile/account context afresh, not persistent physical-window identity. Read current native state before every UI action; task-permitted window/tab selection may prepare the target, followed by another observation. Collection, job/receipt inspection and recruiting actions still require the bound profile, official page and account. Pause on unresolved window selection; titles and snapshot indices are not stable IDs. Never omit app-scoped evidence or infer missing capability solely from a missing window ID.
- For legacy native work, run the exact `work begin` command only when the current CLI response offers it, before an allowed action, and submit only actual UI observations with its nonce and binding. `reconcile_only` permits receipt inspection, never another send or submit click. Handle technical uncertainty through the returned recovery protocol; relay the user handoff only when `requires_user_action=true`. Do not fall back to CDP, browser JavaScript, hidden site APIs or another driver.
- For an eligible read-only collection failure, follow the returned `work recover` after one explicit confirmation covering closure of the failed task and verification of the same Chrome profile/platform account. Preserve the round, request, Discover, completed pages and candidates; External-action work cannot use this recovery. A separate `window_recovery` offer can recover an initial delivery inspection only before any action history on that job, with the same explicitly confirmed profile/account and approved list. The agent inspects actual windows and tabs: a changed title or foreground tab alone does not prove the window was lost, and an old title must not be copied as fresh evidence. Follow the [onboarding recovery sequence](docs/agent-onboarding.md#codex-native-execution-first) for older clients; do not send an unknown new command to the old parser or reset observation attempts by repeating recovery.
- Recovery material errors preserve the original request and binding. Follow the typed cause and original recovery command; never substitute a newer resume into an old signed plan. A missing binding may be restored only from its verified signed snapshot after current material and successful browser evidence agree. If the CLI reports `recovery_requires_new_round=true`, obtain explicit confirmation to finish the old round before serial confirmed skips and a new resume/role/city selection. Technical recovery consent alone does not authorize that change. When `recovery_receipt_saved=true`, do not repeat browser actions or create another receipt; follow the returned continuation. See [material recovery](docs/agent-onboarding.md#native-recovery-material).
- Keep account ownership, signed search scope, user-confirmed cities and roles, full final preview and per-platform delivery authorization unchanged. Default platform greetings are not custom-message success; resume and application evidence remain separate. Uncertain external outcomes remain unresolved and are never retried by clicking again.
- The CDP and driver-specific rules below apply to read-only collection and legacy maintenance. They do not authorize overriding the current task executor. Built-in delivery uses only the packaged runtime through `work run`; legacy native tasks keep their original restrictions. The Skill is operating guidance, not a technical interceptor of host UI actions.

- On Liepin `liepin_verification_required`, keep the existing browser tab and stop for the returned user prompt. Only after the user completes verification, run the exact `next_suggested` Discover command. Completed query pages and collected candidates resume from the preserved account-bound checkpoint; do not restart the round, request another login or repeat completed searches. Explicit no-results or verified final-page evidence retires only that query. An older request without a checkpoint remains preserved; never invent missing progress.

- Diagnostics and upgrade checks verify the original round resume binding or confirmed workbench preparation before requiring a local profile. A missing local profile alone does not authorize reanalysis, a new round or a binding change. Follow `resume_readiness`, typed quote errors and the exact continuation; existing-work recovery does not obtain a prospective analysis quote.

- Before suggesting a paid pass, run `jobagent doctor env`. Read `environment_healthy` separately from `workflow.ready`. Eligible new accounts receive a 3-day welcome pass with 30 shared credits after account verification and the first successful sign-in — no card required, nothing renews automatically. If Core returns `signup_trial_active` for a grandfathered account, report the returned balance and expiry and continue with the top-level `next_suggested` when no user action is pending; do not block on the absence of a paid pass. Suggest a pass only for `insufficient_credits` with `paid_pass_required=true`.
- `jobagent init` returns `workbench_url=https://agentmesh360.com/workbench/` for the first-run handoff. Existing accounts may receive top-level `announcements` once after a successful account-verified command. For `id=jobagent_workbench_launch_202608`, show a non-blocking information card when the current host interface supports it, or a concise localized message with the URL, then continue the original `next_suggested`. Never ask for acknowledgement, rerun `init`, stop the recruiting workflow, or repeat the announcement.
- Forward managed-update stages once in the user's language. Do not ask permission for a signed automatic update or stop after `client_update_completed`; continue the original command on `client_command_resumed`. Stop only on `client_update_failed`, report its recovery fields, and never expose command arguments in update telemetry.
- If `client_update_failed` reports `release_artifact_hash_mismatch`, use the returned official-installer recovery command once and then continue the original command. This repairs canonical Git archive configuration without deleting `~/.jobagent`, the managed Chrome profile, credentials, profiles, rounds, decisions or audits. Never bypass the tag, commit, signature or archive check.
- When a cloud command returns `retryable=true` and `request_preserved=true`, execute its exact `next_suggested` command immediately without asking the user to retry, re-login or recollect jobs. A failed Discover start reuses its persisted `request_id` and reports `billing_status=not_charged`; a failed decision reuses its `discover_id` and preserved candidates without an additional charge. Do not start a replacement round.
- During a classified transient cloud outage, `round status` and an explicitly confirmed `round skip` may return account-bound local state with `offline=true` and `stale=true`. Continue from that workflow, but never report a platform as skipped unless the skip command returns `ok=true`. `offline_account_proof_required` and `offline_account_proof_mismatch` are hard recovery boundaries: do not edit `state_owner.json`, claim another account's state, delete `~/.jobagent`, or delete the Job Agent Chrome profile.
- For Zhilian, treat every `kw...` URL segment as opaque platform state. Never report it as the cloud search keyword, feed it back into another search, or use it as grounds to skip Zhilian; trust the CLI's readable `query`, machine-readable error and `next_suggested`.
- A managed Zhilian Chrome profile may contain both the current homepage and an older result tab. Do not choose or close a tab manually. The CLI may adopt one uniquely changed official target after a visible city action, but it must still verify the requested readable city, original query and result state; ambiguous target changes remain fail-closed and preserve the request without another charge.
- Zhilian search submission succeeds only after the readable input and a real route, history, navigation or result-state change are verified. The CLI may try controlled input, the search button, input Enter and form submit once each in a bounded sequence. For `zhilian_search_input_not_committed`, `zhilian_search_submit_control_not_activated` or `zhilian_search_transition_not_observed`, relay the redacted `diagnostics.action_receipt`, do not rerun Discover, and execute the returned read-only `browser diagnose`. `zhilian_search_navigation_pending` has a separate bounded recovery and must never be described as a city-evidence failure.
- Treat each signed Zhilian `page_limit` as an upper bound. Explicit no-results or verified final-page evidence ends only that readable query; later signed queries continue. When all queries return `no_candidates` with `search_exhausted=true`, show the empty outcome and stop for the user's explicit skip decision instead of repeating Discover.
- Zhilian may keep a search page in `loading` or retain a generic login/register entry after the account area is ready. That generic entry is weak login evidence and must not override independent account-navigation plus resume/activity evidence. A visible credential form or login challenge is strong evidence; if strong login and strong account evidence coexist, remain `unknown` and stop safely. Treat `zhilian_session_state_unknown` and `zhilian_page_state_unknown` as inconclusive, not logged out; follow their exact recovery and do not ask for another login unless the CLI returns `zhilian_login_required`. Never hard-code a replacement `jl` city code. An existing numeric city route describes only the current page and cannot prove a newly requested city; if its readable city differs, continue through an exact official target-city route and do not collect the old page. An independently verified readable city slug may continue to submit the original readable SearchPlan query without a numeric code, but city-homepage recommendations are not search results. The result route must change and re-verify the readable query and city before candidate extraction; a later numeric code is cached only after cross-verification.
- For Liepin, never guess or hard-code a city code. Resolve an unbundled target city from official city links on the current trusted result page, then use a bounded official search-results fallback before the city directory. A readable official city-slug route may continue without a numeric code only after the route changes and the page metadata plus title, visible search input plus URL query, and a real result or explicit no-result state all agree. Keep pagination on that route, reject city-homepage recommendations and stale cross-city controls, and cache a later numeric code only after independent cross-verification. A city-directory redirect to the candidate homepage is not login evidence. On failure, preserve the round, browser profile and Discover request.
- During an authorized Liepin send, open every reviewed signed job-detail URL directly. Do not rebuild a city search or require a numeric city code before delivery. Verify the exact signed detail route before any platform action; only an observed login wall may request login. A pre-action failure must preserve the original preview, authorization and round with zero additional credits.
- Never guess or hard-code a Liepin city code. The CLI resolves an unbundled target city from Liepin's official city directory, then requires independent agreement among the readable city control, page metadata or title, original readable query, and a real result or explicit no-result state. Cache city metadata only after that verification; reject an older tab showing another city. On a city-resolution failure, preserve the current round, browser profile and Discover request, and follow the exact returned recovery command without starting another round or clearing state.
- Follow the persisted workflow and `next_suggested`; never invent a parallel or batch-login workflow.
- Confirm target work locations after connecting the account and before resume preparation or platform login. Mainland China targets use Boss -> Liepin -> Zhilian -> 51Job; targets outside mainland China use LinkedIn native Easy Apply when enabled by the service. Nationality, residence and interface language never select the platform. Follow the signed platform plan and finish each platform's complete chain before starting the next one. Existing in-flight rounds keep their original plan.
- Starting a job-search round authorizes discovery and signed review, not final delivery. Each platform's complete final list requires a separate structured user confirmation before send.
- When review returns `event=delivery_preview` with `error=interaction_required`, show every row in `delivery_preview.items`, then stop for the declared confirmation. Offer exactly `confirm_all`, `exclude_jobs`, and `cancel_delivery`; never choose for the user. Use the native card when callable, otherwise relay `delivery_preview.fallback_text` unchanged.
- For exclusions, pass each displayed job number as `--exclude-index`, show the regenerated complete list, and stop for final confirmation again. Run send only after `interaction respond` returns `event=delivery_authorized` and an exact command containing both `--preview-id` and `--authorization-id`.
- If send returns `delivery_preview_required` or `delivery_confirmation_required`, execute only its safe review recovery command. Preserve prior promotions and exclusions, do not recollect or recharge, and obtain a fresh user confirmation before delivery.
- If 51Job send returns `delivery_verification_indeterminate` with `retryable=true` and `request_preserved=true`, execute the exact `next_suggested` command with the same preview and authorization. The client reconciles pending clicked jobs from current `we.51job.com` evidence without clicking them again and continues the remaining authorized batch. Do not repeat Discover, clear local state, rebuild the round, or treat the separately authenticated legacy history domain as the current session authority.
- If 51Job send returns `completion_state=completed_with_unresolved`, do not execute send again. Report cumulative delivered, unavailable and unresolved outcomes separately, then execute the exact audit continuation. A terminal unresolved item is neither delivered nor failed and must never be reopened or clicked again.
- If an upgraded Zhilian review repairs incomplete title, company, or salary fields, follow its exact `next_suggested` review command. The repair is bound to the original signed Discover and detail URLs, adds zero credits, replaces only the stale preview and unanswered interaction, and must stop again at the regenerated complete delivery preview for user confirmation. Never start another round or Discover for this recovery.
- `review` jobs require explicit user-selected IDs and `--confirm-promote`. Never auto-promote `rejected` jobs.
- Stop and relay the exact prompt whenever the CLI returns `requires_user_action=true`.
- Never delete `~/.jobagent` or the Job Agent Chrome profile as a general upgrade fix. Follow `client_upgrade_required`, `conflicts`, and `next_suggested`.
- Local profiles, rounds, signed decisions, archives and audits are account-bound. Never silently claim legacy state or bypass an account mismatch; preserve the explicit `account bind --confirm-legacy` and `account switch --new-state` handoffs.
- `jobagent round start` is the only operation that creates a round. Status, doctor, browser helpers and platform internals must not create one implicitly.
- Mainland searches require at least one user-confirmed target city. Outside-mainland searches use confirmed country, state, city or metropolitan-area targets. Resolve location and distance ambiguity through the exact returned interaction, without guessing. For the legacy mainland path: If `resume analyze` returns `target_cities_required`, ask for the cities and rerun the same resume command with `--target-cities`; the rejected attempt did not call the cloud or consume profile-analysis credits. If an older profile reaches `round start` without cities, continue its shared `target_city_input` interaction through the exact interaction ID with repeated `--target-city` arguments. Never infer a city from the browser location, documentation, fixtures or another user.
- After cities are confirmed, a new `jobagent round start` returns the shared AgentMesh360 `interaction_required` target-role confirmation. Use a native prompt card only when the host exposes that interface in the current surface and mode. Codex uses the ready-to-call `host_presentations.adapters.codex.arguments` when `request_user_input` is callable and maps answers through `answer_mapping` or `free_text_other`; other hosts map the declared fields and options exactly. Use `default_option_ids` for the recommendation and continue with `jobagent interaction respond` using the exact interaction ID. If the current mode does not expose cards, relay `interaction.fallback_text` unchanged; do not claim the host itself lacks card support. Only a CLI-accepted response may create the round. If the user already named the role, pass it directly with `round start --target-role` and do not ask again.
- Never infer user intent from README, skill examples, fixtures, prior users or a saved pre-policy-v2 profile. Pass `--target-role` only when the current user explicitly named it. Otherwise omit the flag and complete the returned interaction; this confirmation does not require another resume-analysis charge.
- A round bound to a workbench resume derives its suggested role and profile digest from that resume's own bound material, never from the local profile snapshot, and delivers only the binding's direction. Confirmed cities prefer the bound material's cities and fall back to this machine's last confirmed cities only when the resume names none. If the user deliberately wants a different direction, guide them to re-bind a matching resume: answer the target-role card with `--choice rebind_resume` and re-run `jobagent round start` (or keep the classic path with `--no-resume-binding`). Direct `--target-role` values outside the bound direction and `append_roles`/`replace_roles` responses on a bound card are refused by design; relay the refusal instead of working around it. Never attach a binding to an active round whose confirmed intent already points at a different direction; guide the user to finish or skip that round first, or re-select a matching resume. A 409 `resume_profile_invalid` (client error `resume_binding_profile_incomplete`) means the binding is valid but the resume's workbench analysis profile is unconfirmed: keep the staged binding and pending interaction, guide the user to complete and confirm the analysis in the workbench before retrying, or fall back to `jobagent round start --no-resume-binding`.
- For browser incidents, preserve the Chrome profile and use the read-only `jobagent browser diagnose --platform <platform>` before asking for another login. `unknown` or `conflicting` login evidence is inconclusive.
- When a cloud command returns `retryable=true` and `request_preserved=true`, run its exact `next_suggested` command without asking the user to retry, re-login or recollect jobs. An expired but otherwise valid signed SearchPlan is renewed against the same `request_id` and `discover_id` with zero renewal charge; never create a replacement round or recollect jobs. Signature, account and context mismatches remain hard stops.
- Native `delivery_batch_followup` and `delivery_platform_followup` are required user choices, not final completion. Report verified counts, show every option and wait for an actual answer using the exact interaction ID. `work next` restores the same card. Continuing revalidates the original list and preserves receipts; ending explicitly skips the remainder. Later platforms still require separate final delivery confirmation.
- Normal audit output is compact. Use round-level summaries by default and expand bounded failures/details only when investigation requires records.
- New Boss greeting work requires a read-only check of the existing exact job conversation in the official message center before send. Follow that task; do not send from a detail popup. Pending messages remain uncertain and terminal unresolved sends are never reopened. Existing issued work keeps its original permission and receipt contract.
- For an explicit greeting refresh on a never-authorized Boss/Liepin list, use the existing preview/review command with `--refresh-greetings`; do not rewrite cloud text. Preserve candidates, choices and history, then show the full new preview for fresh confirmation. Authorized, cancelled or attempted lists are ineligible; unresolved sends remain terminal.
- Boss and Liepin require signed, non-empty personalized greetings of at most 100 characters and exact outgoing-message evidence. Zhilian and 51Job are resume-submit-only and must never be reported as greeting delivery.

- LinkedIn applications use the confirmed existing resume attachment and supported form types. Merge missing factual answers, verify the complete current preview, and obtain explicit submission authorization. External employer applications and new resume uploads are outside this capability. Unknown outcomes stay read-only; never submit again to obtain a receipt.

## Safety Rules

- Do not add internal-only strategy, progress, launch reports, admin runbooks, server operations, private prompts, infrastructure details, or secrets to this public repo.
- Use public-safe wording. Avoid exposing anti-abuse internals, platform evasion language, or private operational tactics.
- Do not weaken signed-decision verification, platform order, user-intervention prompts, review overrides, delays, audit logging, or privacy boundaries without a clear product decision.
- User resumes, cookies, local profiles, API Keys, and audit logs are sensitive.
- Real browser actions are serial. Never run shared Chrome sessions or shared audit/state writes concurrently.

## Collaboration Rules (added 2026-08-27 per Ferdinand)

- Multiple agents (codex, zcode) work here concurrently. Branch naming:
  `<agent>/<short-description>-<YYYYMMDD>`; always branch from the latest
  `origin/main`; never force-push `main`.
- **Worktree/branch merge-back**: if work developed in a worktree or branch
  ships anywhere (release, docs users install, skills users download), the
  same session that shipped it must land it on `main` and push. Shipped
  artifacts that `main` does not contain are a P0 process violation.
  Remove worktree registrations once merged; docs/review-only branches must
  be resolved (merge or delete) within one week.

## Current Focus

This repository should remain a clean public distribution surface: installable CLI, public docs, public skills, tests, and user-safe onboarding. Internal R&D decisions belong elsewhere.

## Done Means

- Public wording and links are safe for GitHub.
- `pytest` or a focused CLI smoke check was run, or the final answer explains why not.
- README, onboarding, Skills, and CLI output agree on platform order, user-confirmed delivery, review overrides, upgrade recovery, and user-intervention points.
- The final handoff lists changed files, verification, and whether any real platform/session data was touched.

## Reflow Duty (owner decision 2026-09-19)

Any change merged or released from this repo must be reflowed into the
internal R&D layer (`~/Job Agent`, client side `src/jobagent/`) in the same
working session: apply the code there and commit it. A `docs: record`
progress entry in the internal ledger is not the reflow. After reflowing,
run `scripts/reflow_check.py` inside the internal repo and include its
exit status in the handoff. Version constants in the internal layer follow
this repo's release tag.

## 项目开发与发布公约

1. 从原项目目录核对工作区、远端、工作树和开放的 PR。每轮从最新的 `main` 开始，按需建立短期分支和临时工作树，登记任务和退出条件。不得覆盖他人改动。
2. 临时工作树仅用于开发和测试。验收通过后合回 `main`，同步 GitHub，逐字核对本地与远端提交号。合并冲突或核对失败时停止发版。官网四语内容、Web 的 `/app/` 和旧链接、回调均须保留。
3. 正式包必须来自已经同步的干净主线。执行公约 §9.4 的出包前检查，从同一确定的主线提交构建并核对实际包。禁止从功能分支、临时工作树或混拼目录直接出正式包。未经授权不得上线。
4. 发布后回读版本，登记提交号、摘要、回执和回退依据。随即清理本轮不再需要的工作树、本地和远端分支、临时服务及构建缓存，回读并汇报。保留未保存工作、在用任务、签名、发布包及独有证据。下一轮重新从更新后的 `main` 开始。

## 9. Project covenant: main, verification and cleanup

This public-client covenant supplements the existing collaboration and safety rules. Keep repository instructions public-safe; no private operational records, local machine paths or credentials belong here.

The four clauses in [项目开发与发布公约](#项目开发与发布公约) above remain
the policy. The following procedures supply their executable checks and
evidence requirements.

### 9.1 Start from the original checkout

- Begin each task in the original project directory. Inspect its branch, tracked
  and untracked changes, remotes, all registered worktrees, local/remote branches
  and open PRs. Inspect active Git hooks, CI triggers, repository rules, external
  deployment integrations and scheduled dependencies before a Git mutation.
- Fetch the current `origin/main`. Fast-forward the original checkout only when
  it is clean and already on `main`; preserve other branches and uncommitted
  work. Never reset, force-push, overwrite a directory or merge unrelated work.
- Start a short-lived branch/worktree from that refreshed main. Record owner,
  scope, base SHA, worktree and exit conditions in the task record. Coordinate
  with other sessions/devices before changing shared refs. The next task starts
  again from the newly updated main, not a previous task branch.

### 9.2 Develop and validate the exact change

- Temporary worktrees are for development and testing. Stage only the reviewed
  file list. Keep existing rules and language, and inspect the exact candidate
  diff and applicable tests before pushing it.
- Documentation-only edits require facts, links, anchors, executable examples
  and public-boundary checks. Required repository CI still applies; do not skip
  checks, auto-approve a PR or bypass branch protection. CI test packages are
  disposable verification outputs, not authorized release packages.
- If a change touches website surfaces, retain the supported four-language
  content, Web `/app/`, legacy links and callbacks. These obligations apply to
  existing affected features; they do not introduce a website into this repo.
- A push, PR or merge that triggers deployment or distribution needs the
  corresponding authorization. If that boundary or an external review blocks
  landing, keep a readable local candidate and, when safe, a documentation
  branch/PR; record the precise blocker instead of weakening a gate.

### 9.3 Land and read back

After applicable acceptance, merge only this reviewed scope into `main` through
repository rules and synchronize GitHub. Compare complete local HEAD,
`origin/main` and live GitHub main SHAs character for character. A conflict,
failed/unknown required check or SHA mismatch stops release. A successful PR
merge does not move another checkout: fast-forward a clean original `main`,
otherwise retain its work and report that the canonical directory is not ready.
Keep validation, merge, deployment, public availability and user acceptance
separate. Do not publish, deploy, tag or update a managed upgrade manifest
without authorization.

### 9.4 Pre-package main-line gate and actual deliverable

Official packages must be built in the original project checkout from one
identified, clean, synchronized main commit. Never ship from a feature branch,
a temporary worktree or a mixture of directories. Review ignored build inputs
and old outputs separately; a clean Git status does not validate cached files.

After the §9.1 hook/integration review, run this complete Bash block **from the
original project root** immediately before an authorized official build. It
performs no build or release. Every failure stops the build; do not suppress its
exit status. Network failure is a failed gate.

```bash
bash <<'JOBAGENT_MAIN_GATE'
set -euo pipefail
jobagent_fail() { printf '%s\n' "STOP: $*" >&2; exit 1; }
jobagent_root=$(git rev-parse --show-toplevel)
[ "$(pwd -P)" = "$(cd "$jobagent_root" && pwd -P)" ] ||
  jobagent_fail 'run from the original project root'
[ "$(git rev-parse --path-format=absolute --git-dir)" = \
  "$(git rev-parse --path-format=absolute --git-common-dir)" ] ||
  jobagent_fail 'a linked worktree cannot produce an official package'
[ "$(git branch --show-current)" = main ] || jobagent_fail 'not on main'
[ -z "$(git status --porcelain=v1 --untracked-files=all)" ] ||
  jobagent_fail 'tracked or untracked changes exist'
for jobagent_origin in "$(git remote get-url origin)" "$(git remote get-url --push --all origin)"; do
  case "$jobagent_origin" in
    https://github.com/jiyangnan/AgentMesh-JobAgent.git|https://github.com/jiyangnan/AgentMesh-JobAgent|git@github.com:jiyangnan/AgentMesh-JobAgent.git) ;;
    *) jobagent_fail 'origin must identify this GitHub repository' ;;
  esac
done
git fetch --prune origin
jobagent_head=$(git rev-parse --verify HEAD)
jobagent_tracking=$(git rev-parse --verify origin/main)
jobagent_live=$(git ls-remote --exit-code origin refs/heads/main)
[ "$jobagent_live" = "$(printf '%s\trefs/heads/main' "$jobagent_head")" ] ||
  jobagent_fail 'HEAD differs from live GitHub main'
[ "$jobagent_head" = "$jobagent_tracking" ] ||
  jobagent_fail 'HEAD differs from origin/main'
[ "$(git rev-parse HEAD)" = "$jobagent_head" ] &&
[ "$(git branch --show-current)" = main ] &&
[ -z "$(git status --porcelain=v1 --untracked-files=all)" ] ||
  jobagent_fail 'the checkout changed during the gate'
printf 'HEAD=%s\norigin/main=%s\nGitHub/main=%s\n' \
  "$jobagent_head" "$jobagent_tracking" "${jobagent_live%%[[:space:]]*}"
JOBAGENT_MAIN_GATE
```

Save the successful full SHA in the build record. Use the repository's existing
build/release procedure and approved toolchain/lockfiles from that exact checkout,
then rerun the gate and require the same SHA. If main moved, stop rather than
labeling the old output as the new source. Record command parameters and actual
output filenames, versions, hashes and verification receipts. Do not promote a
CI test package into an official artifact.

Verify the **actual wheel selected for release**, with no stale extra wheels in
`dist`, using the existing isolated-install gate (this does not build a wheel):

```bash
python scripts/ci/native_package_gate.py --wheel-dir dist
```

Also inspect the selected package's installed CLI version, packaged runtime and
Skill contents, and retain that gate's exit code. For a Git-archive/Skill delivery,
verify the actual chosen archive and installed contents with the existing release
contract instead of claiming wheel checks cover it. The release commit, immutable
tag, canonical archive digest and signed manifest must agree; preserve existing
signature/hash and previous-version upgrade checks. A passed source check alone
is not artifact acceptance. No deliverable exists until it has actually been
built and verified under the authorized release workflow.

### 9.5 Read back and close the task

After an authorized release, read back the delivered version and record the full
source commit, artifact digest, receipt and rollback basis. Then audit every task
worktree and local/remote branch against main, open PRs, release/acceptance proof,
ignored files, running processes and automatic/scheduled dependencies.

Before deletion, save recoverable ref/commit inventories and the exit evidence.
Delete only resources proven accepted/merged, unused by all parties/devices and
without unique work or evidence. Ordinary merges need ancestry; squash/cherry-pick
cleanup additionally needs equivalent content, landed changes and explicit exit
proof. An old commit date or an ancestor alone does not establish acceptance or
inactivity. For a remote branch, verify ownership and its exact expected SHA,
then use an exact-ref conditional deletion; stop if the ref changes. Never force
remove a worktree or blindly delete branches/caches.

Clean this task's unused temporary services and regenerable caches once their
purpose ends. Preserve unsaved/untracked files, active work, shared branches,
scheduled dependencies, signatures, release packages and unique evidence. Keep
uncertain resources and list a concrete next step. Read back the final worktrees,
local/remote refs and original checkout; report before/after counts, retained and
deleted items, blockers and rollback evidence. Temporary development state must
not silently become the starting point for the next task.
