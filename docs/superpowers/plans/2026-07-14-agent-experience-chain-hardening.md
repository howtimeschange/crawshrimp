# Agent Experience Chain Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Execution Branch:** `codex/agent-browser-workspace`

**Execution Worktree:** `/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace`

**Goal:** Make the script-first Agent experience complete from natural-language request through editable confirmation, Chrome-backed in-app interaction, result attachment and analysis, or a deliberate one-off/solidified authoring flow.

**Architecture:** Preserve the current headed Google Chrome, isolated profile, Gateway, BrowserBinding and CDP Adapter runtime. The Renderer stays a projection surface and sends only normalized input through a new Electron Main relay after Gateway grants an owner-scoped control lease; it never receives CDP details. Parameter collection becomes a paused prepared-intent state whose submitted values are schema-validated, re-bound to the approval fingerprint, and only then dispatched.

**Tech Stack:** Vue 3 renderer, Electron Main/preload IPC, Python FastAPI/SQLite Gateway, Chrome DevTools Protocol Screencast/Input domains, Node test runner, Python unittest, electron-builder.

## Global Constraints

- Do not replace the current headed Chrome/CDP execution runtime with `WebContentsView`.
- Keep Chrome’s isolated `.crawshrimp-dev*/chrome-profile`; never use a user Default profile.
- Renderer must not receive a CDP host, target ID, WebSocket URL, PID, profile path, raw CDP command, or filesystem output path.
- Script injection stays `scripts.search → scripts.inspect → capability_ref → approved scripts.run`; the input relay must never execute arbitrary page JavaScript.
- A control lease pauses Agent actions on the same Binding and is revoked on timeout, window close, binding release, or run terminal state.
- `author.*` stays restricted to an explicit development zone and installation remains an audited approval.
- Preserve existing unrelated edits to `app/src/renderer/components/AgentTaskStrip.vue` and `tests/browser-workspace-ui.test.js`.

---

## File map

| File | Responsibility |
| --- | --- |
| `app/agent-worker/test/qualityFixes.test.mjs` | Worker private-Gateway regression fixture. |
| `app/agent-worker/src/gatewayClient.mjs` | Safe Gateway error decoding for worker-visible failures. |
| `core/api_server.py` | Gateway routes, prepared runtime bridge, control-lease authority and CDP relay. |
| `core/agent/service.py` / `core/agent/store.py` | Prepared-intent pause/update/reapproval, durable status/events and result-file linkage. |
| `core/agent/capabilities/scripts.py` | Param-schema validation plus `capability_ref` binding. |
| `app/src/main.js` / `app/src/preload.js` | Trusted BrowserInputRelay IPC only. |
| `app/src/renderer/components/BrowserViewport.vue` | Editable input surface and control/takeover state. |
| `app/src/renderer/components/AgentApprovalCard.vue` | Schema-driven parameter/table confirmation card. |
| `app/src/renderer/views/AgentWorkbench.vue` / `BrowserWorkspace.vue` | Pending-parameter, explore-review and binding lifecycle orchestration. |
| `app/build.yml` / `core/agent/tool_harness.py` | Project-skill packaging and packaged-runtime discovery. |
| `tests/test_agent_*` / `app/src/**/*.test.js` | L0/L1 contracts; Electron/relay checks. |
| `scripts/agent-l2-experience-smoke.*` (new) | Explicit opt-in local Chrome gold-path runner and report. |

## Task 1: Restore the Worker private-Gateway regression contract

**Files:**

- Modify: `app/agent-worker/test/qualityFixes.test.mjs:93-204`
- Test: `app/agent-worker/test/qualityFixes.test.mjs`

**Consumes:** `GatewayClient.emit()` sends `POST /agent/worker/turns/{turnId}/events` with a bearer token.

**Produces:** A test fixture matching the route accepted by `core/api_server.py:6984`, so fresh-bootstrap and per-turn-token coverage is green for the actual protocol.

- [ ] **Step 1: Keep the current focused regression red before a code change.**

  Run:

  ```bash
  node --test app/agent-worker/test/qualityFixes.test.mjs
  ```

  Expected: the two `start_turn` tests fail because their mock accepts obsolete `/agent-worker/events`, while the Worker calls `/agent/worker/turns/{turnId}/events`.

- [ ] **Step 2: Change only the two mock route matchers and assertions.**

  Replace the old event branch with a matcher that accepts the turn-scoped route and records both its turn ID and `Authorization` header:

  ```js
  if (req.url?.startsWith('/agent/worker/turns/') && req.url.endsWith('/events')) {
    const turnId = decodeURIComponent(req.url.split('/')[4])
    authorizations.push([`event:${turnId}`, req.headers.authorization])
    res.setHeader('content-type', 'application/json')
    res.end(JSON.stringify({ ok: true }))
    return
  }
  ```

  In the first test the same branch may omit `authorizations`; in the private-token test assert `event:turn-private-a` and `event:turn-private-b` each carry their own bearer token.

- [ ] **Step 3: Run the focused test and the affected Worker suite.**

  ```bash
  node --test app/agent-worker/test/qualityFixes.test.mjs app/agent-worker/src/runtimeAdapter.test.mjs
  ```

  Expected: all tests pass; no production endpoint or credential behavior changed.

- [ ] **Step 4: Commit the isolated fixture repair.**

  ```bash
  git add app/agent-worker/test/qualityFixes.test.mjs
  git commit -m "test(agent): align worker gateway event fixture"
  ```

## Task 2: Preserve a safe, actionable terminal failure through the chat

**Files:**

- Modify: `app/agent-worker/src/gatewayClient.mjs:89-117`
- Modify: `core/api_server.py:344-386`
- Modify: `core/agent/service.py:838-887`
- Modify: `app/src/renderer/utils/agentWorkbenchState.js`
- Test: `app/agent-worker/test/qualityFixes.test.mjs`
- Test: `tests/test_agent_c1_tools.py`

**Consumes:** A task-run terminal record with `status`, a human-safe `error`, `phase`, `run_uid` and `browser_binding_id`.

**Produces:** A typed public failure event that tells the user to sign in/open the required page without leaking task paths, CDP metadata, credentials or stack traces.

- [ ] **Step 1: Add a failing Python contract test for an `ensure_target` login failure.**

  Build a fake bridge terminal payload and assert the tool-call error/event contains the safe message and a public reason code:

  ```python
  terminal = {"status": "error", "terminal": True, "success": False,
              "error": "页面未加载或未登录，请先打开 Temu 商品数据页面",
              "phase": "ensure_target"}
  # after approval: assert error.code == "target_not_ready"
  # assert error.message contains "未登录" and not "ws://" or "/Users/"
  ```

- [ ] **Step 2: Confirm the failure is red for the current generic `script run failed: error` behavior.**

  Run:

  ```bash
  ./venv/bin/python -m unittest tests.test_agent_c1_tools -v
  ```

  Expected: the new assertion fails before implementation while existing runtime tests pass.

- [ ] **Step 3: Carry public failure fields without exposing internals.**

  Extend `wait_run_terminal()` to return `failure_code` derived from whitelisted task phases and a bounded `error`; make `_run_script_with_prepared_approval()` emit a `run_failed` worker event before re-raising. In `GatewayClient.#request()`, parse JSON only to use an allowlisted `detail/error/message` as the error message; retain the HTTP status as structured metadata and never include response headers/body wholesale.

  The public event shape is:

  ```json
  {
    "run_ref": "opaque-or-empty",
    "browser_binding_id": "bb_public",
    "code": "target_not_ready",
    "message": "页面未加载或未登录，请在抓虾内完成登录后重试。",
    "can_request_control": true
  }
  ```

- [ ] **Step 4: Add the Renderer reducer case and retry UX.**

  Store only `code`, `message`, `can_request_control` and public binding ID. Show “在抓虾内登录后重试” when input relay is available; before that feature ships, show the explicit takeover fallback rather than the generic failed state.

- [ ] **Step 5: Run focused tests.**

  ```bash
  ./venv/bin/python -m unittest tests.test_agent_c1_tools -v
  node --test app/agent-worker/test/qualityFixes.test.mjs app/src/renderer/utils/agentWorkbenchState.test.js
  ```

  Expected: safe login failure is preserved and an arbitrary backend error remains redacted.

- [ ] **Step 6: Commit.**

  ```bash
  git add core/api_server.py core/agent/service.py app/agent-worker/src/gatewayClient.mjs \
    app/src/renderer/utils/agentWorkbenchState.js tests/test_agent_c1_tools.py \
    app/agent-worker/test/qualityFixes.test.mjs
  git commit -m "fix(agent): surface safe browser target failures"
  ```

## Task 3: Make parameter and table confirmation a real pause, not an auto-filled approval

**Files:**

- Modify: `app/agent-worker/src/runtimeAdapter.mjs:115-161` and auto-chain handling
- Modify: `core/agent/store.py` and its schema migration helpers
- Modify: `core/agent/service.py`
- Modify: `core/api_server.py`
- Modify: `app/src/main.js`, `app/src/preload.js`
- Modify: `app/src/renderer/components/AgentApprovalCard.vue`
- Modify: `app/src/renderer/views/AgentWorkbench.vue`
- Test: `tests/test_agent_approval_orchestration.py`
- Test: `tests/test_agent_full_catalog_matrix.py`
- Test: `app/src/renderer/components/AgentApprovalCard.test.js` (new)

**Consumes:** `scripts.inspect` parameter schema, staged turn attachments and a proposed params object.

**Produces:** `awaiting_input` prepared intent; a schema-driven form; an immutable reapproval using the user-submitted canonical params.

- [x] **Step 1: Write failing backend tests for required values.**

  Cover three cases:

  ```python
  # required text has no supplied value -> awaiting_input, never __agent_auto__
  # required file/table parameter accepts only a same-session staged attachment_id
  # submitted params change -> old approval cannot be consumed; a new args_hash is required
  ```

  Keep the all-catalog fake matrix deterministic by supplying declared fixture values through its test helper rather than production auto-placeholders.

- [x] **Step 2: Verify the tests fail for the current auto-fill behavior.**

  ```bash
  ./venv/bin/python -m unittest \
    tests.test_agent_approval_orchestration \
    tests.test_agent_full_catalog_matrix -v
  ```

  Expected: current Worker fills missing required text with `__agent_auto__{field}` and dispatches directly.

- [x] **Step 3: Add the durable input-pause contract.**

  Add an `awaiting_input` state to the prepared intent lifecycle containing `params_schema`, proposed values, permitted staged `attachment_id`s, a schema fingerprint and expiration. Add a turn-scoped API/IPC method that accepts only public values/attachment IDs, validates them with the same ScriptCapabilities schema used by `scripts.run`, re-creates the canonical args hash and then creates the approval.

  Do not allow a Renderer-supplied path, `output_ref`, task ID, capability reference or unlisted field.

- [x] **Step 4: Replace the display-only approval params with an input form.**

  Render `text`, `number`, `select`, `radio`, `checkbox`, `date_range`, `textarea` and file/table fields from schema. The card must expose “返回修改” before approval, show selected staged filenames rather than paths, and disable submit until all required visible fields pass client-side validation. The server remains authoritative.

- [x] **Step 5: Stop Worker auto-filling user-required values.**

  Change `defaultParamsFromSchema()` so it may use an explicit default but returns a `missingRequired` collection. The execute auto-chain must emit a concise chat request and stop after `scripts.inspect` when that collection is nonempty. The existing `mode=new` and `time_range=近7日` example may continue because both values were explicitly supplied.

- [x] **Step 6: Add component and integration tests.**

  ```js
  assert.equal(form.submitDisabled, true)
  await form.selectAttachment('att_valid')
  assert.deepEqual(emitted.params, { cloud_path: '/safe-logical-value', item_codes_attachment_id: 'att_valid' })
  ```

  Test stale approval rejection after editing one field and test raw filesystem path rejection.

- [x] **Step 7: Run the cross-layer suite.**

  ```bash
  ./venv/bin/python -m unittest \
    tests.test_agent_approval_orchestration \
    tests.test_agent_full_catalog_matrix \
    tests.test_agent_result_files_ux -v
  node --test app/agent-worker/src/runtimeAdapter.test.mjs \
    app/src/renderer/components/AgentApprovalCard.test.js
  ```

- [x] **Step 8: Commit.**

  ```bash
  git add core/agent app/agent-worker/src/runtimeAdapter.mjs app/src/main.js app/src/preload.js \
    app/src/renderer/components/AgentApprovalCard.vue app/src/renderer/views/AgentWorkbench.vue tests
  git commit -m "feat(agent): collect required script parameters before approval"
  ```

> **Completed 2026-07-14:** `eb534b1b feat(agent): require editable script params before run`.
> Verified with 44 focused Python tests, 19 focused Node tests, Vite production build, and `git diff --check`.

## Task 4: Ship the leased Chrome-backed BrowserInputRelay

**Files:**

- Modify: `core/api_server.py`
- Modify: `core/browser_workspace.py` and binding-store module owning `browser_bindings`
- Modify: `app/src/main.js`, `app/src/preload.js`
- Modify: `app/src/renderer/components/BrowserViewport.vue`
- Modify: `app/src/renderer/views/BrowserWorkspace.vue`
- Test: `tests/test_browser_workspace*.py` (existing suite) and `tests/test_browser_input_relay.py` (new)
- Test: `app/src/browserMediaManager.test.js`, `app/src/renderer/utils/browserViewport.test.js`

**Consumes:** A public `browser_binding_id`, render-process identity, screencast viewport revision and control-lease token.

**Produces:** A bounded `requestControl → input → releaseControl` protocol that maps events to the bound target through CDP `Input.dispatch*` only.

- [ ] **Step 1: Add failing lease/security tests before UI work.**

  Assert rejection for wrong session/window, expired lease, stale viewport revision, wrong binding, out-of-bounds coordinates and unsupported CDP method. Assert run terminal/release clears the lease and that a second lease cannot coexist for the same Binding.

- [ ] **Step 2: Implement Gateway lease endpoints/state.**

  Persist only opaque lease ID, binding ID, owner session/window identity, issued/expiry times and state. `requestControl` pauses the matching Agent run into `waiting_for_user`; `releaseControl` requires a confirmation path before `scripts.control(resume)` can run.

- [ ] **Step 3: Implement Main-process relay as an allowlist.**

  Preload exposes exactly `requestBrowserControl`, `sendBrowserInput`, `releaseBrowserControl`. Main validates IPC sender, obtains authoritative binding/lease data from Gateway, converts CSS coordinates using the frame viewport/DPR and only emits these CDP commands:

  ```text
  Input.dispatchMouseEvent
  Input.dispatchKeyEvent
  Input.dispatchWheelEvent
  Input.insertText
  ```

  Reject `Runtime.evaluate`, `Page.navigate`, arbitrary JSON and any caller-provided target/socket information.

- [ ] **Step 4: Make `BrowserViewport` interactive only while leased.**

  Replace the permanent `pointer-events: none` with listeners that produce normalized pointer, wheel, key and composition events. Keep the “只读” badge until lease grant; then show “你正在控制” and a visible release action. Preserve aspect-ratio/letterbox coordinate mapping from `browserViewport.js`.

- [ ] **Step 5: Implement explicit takeover only for known unsupported cases.**

  The fallback reason must be one of `file_chooser`, `os_permission`, `captcha`, `complex_ime` or `site_blocked`. It continues the same binding/profile and keeps Screencast watching; it must not become a normal login flow or stop the watch merely because the user clicked the button.

- [ ] **Step 6: Verify at three levels.**

  ```bash
  ./venv/bin/python -m unittest tests.test_browser_input_relay -v
  node --test app/src/browserMediaManager.test.js app/src/renderer/utils/browserViewport.test.js
  cd app && npm run build
  ```

  Then perform the opt-in L2 login-page check from Task 8 and confirm the Chrome window does not foreground itself.

- [ ] **Step 7: Commit.**

  ```bash
  git add core app/src/main.js app/src/preload.js app/src/renderer tests
  git commit -m "feat(browser): relay leased input to managed Chrome"
  ```

## Task 5: Package and validate the three project skills

**Files:**

- Modify: `app/build.yml:74-95`
- Modify: `app/scripts/after-pack.js` if resource copying is centralized there
- Modify: `core/agent/tool_harness.py:302-360`
- Test: `tests/test_agent_tool_harness.py`
- Test: `app/scripts/after-pack.test.js` (new or existing packaging test location)

**Consumes:** `skills/crawshrimp-probe-skill/`, `skills/web-automation-skill/`, `skills/crawshrimp-adapter-skill/`.

**Produces:** `Resources/python-scripts/skills/…` in every package and a packaged-runtime search root before the source-tree fallback.

- [ ] **Step 1: Write failing packaging tests.**

  ```python
  expected = {"crawshrimp-probe-skill", "web-automation-skill", "crawshrimp-adapter-skill"}
  assert expected <= packaged_skill_catalog(resource_root).keys()
  assert not packaged_skill_catalog(resource_root / "../escape")
  ```

  A Node packaging test must fail if the generated app resource directory lacks any expected `SKILL.md`.

- [ ] **Step 2: Copy only the declared project skill directories.**

  Add an `extraResources` mapping from `../skills` to `python-scripts/skills`, excluding `.DS_Store`, executable caches and arbitrary developer-local files. Do not rely on the incidental FastAPI dependency skills currently present in the Python runtime.

- [ ] **Step 3: Make packaged lookup explicit and fail closed.**

  Pass the packaged Python-scripts root through the backend environment or runtime helper. `_skill_search_roots()` must prefer its `skills` directory when packaged, then the repo root only in development. Record missing declared skills in developer diagnostics; do not silently claim they are included.

- [ ] **Step 4: Run source and packaged checks.**

  ```bash
  ./venv/bin/python -m unittest tests.test_agent_tool_harness -v
  cd app && npm run build
  node scripts/run-electron-builder.js --mac dir --publish=never
  find dist/mac-arm64/抓虾.app/Contents/Resources/python-scripts/skills -name SKILL.md
  ```

  Expected: exactly the three product skill roots are discoverable in the app resources.

- [ ] **Step 5: Commit.**

  ```bash
  git add app/build.yml app/scripts core/agent/tool_harness.py tests
  git commit -m "fix(agent): package exploration and adapter skills"
  ```

## Task 6: Make no-match exploration, one-off completion and solidification visible states

**Files:**

- Modify: `core/agent/tool_harness.py`
- Modify: `core/agent/service.py`, `core/agent/store.py`, `core/api_server.py`
- Modify: `app/src/renderer/utils/agentWorkbenchState.js`
- Modify: `app/src/renderer/components/AgentThread.vue`
- Create: `app/src/renderer/components/AgentExploreReviewCard.vue`
- Test: `tests/test_agent_author_tools.py`
- Test: `app/src/renderer/components/AgentExploreReviewCard.test.js`

**Consumes:** Empty/no-fit `scripts.search`, `browser.observe` findings and author artifact references.

**Produces:** Durable `exploring`, `reviewing_one_off`, `reviewing_adapter`, `installed`, `one_off_completed` events; no UI decision is inferred from assistant prose alone.

- [ ] **Step 1: Add failing event-sequence tests.**

  ```python
  assert event_types == ["explore_started", "explore_findings", "explore_choice_required"]
  assert choose("one_off")["state"] == "one_off_completed"
  assert choose("solidify")["next_tool"] == "author.draft_adapter"
  ```

  Test that `author.install_adapter` is unavailable outside development zone and always requires a fresh install approval.

- [ ] **Step 2: Add an explicit choice capability/event.**

  After no-match or completed investigation, emit public structured findings and a mutually exclusive `one_off` / `solidify` choice. The choice changes only the workflow state; it must not create files or install code.

- [ ] **Step 3: Build the review card.**

  Show target/site summary, observed constraints, proposed params, risks, test evidence and two actions: “本次任务结束” and “固化为抓虾脚本”. Solidification opens the existing draft → validate → install trajectory; the existing approval card remains responsible for the final install decision.

- [ ] **Step 4: Verify.**

  ```bash
  ./venv/bin/python -m unittest tests.test_agent_author_tools -v
  node --test app/src/renderer/components/AgentExploreReviewCard.test.js \
    app/src/renderer/utils/agentWorkbenchState.test.js
  ```

- [ ] **Step 5: Commit.**

  ```bash
  git add core/agent core/api_server.py app/src/renderer tests
  git commit -m "feat(agent): add reviewed explore and solidify flow"
  ```

## Task 7: Complete result-file-to-analysis continuity

**Files:**

- Modify: `core/agent/service.py:860-882,1118-1135`
- Modify: `core/agent/capabilities/data.py`
- Modify: `app/agent-worker/src/runtimeAdapter.mjs`
- Modify: `app/src/renderer/components/AgentThread.vue`
- Test: `tests/test_agent_result_files_ux.py`
- Test: `tests/test_agent_c1_tools.py`

**Consumes:** Successful `result_files` with opaque `output_ref`, same-session analysis request and output egress policy.

**Produces:** A visible “分析此结果” continuation that calls list/preview/summarize before prose and cites only read output references.

- [ ] **Step 1: Add failure-first continuity tests.**

  Verify successful completion emits result files, a follow-up analysis selects only same-session refs, a raw path is rejected, and an output with no preview never yields invented row-level claims.

- [ ] **Step 2: Add a public analysis intent seed.**

  Include `analysis_context: [{output_ref, filename, kind}]` in the safe result-files event. Selecting “分析此结果” inserts a normal user request containing the opaque ref; no absolute path or file bytes enter Renderer state.

- [ ] **Step 3: Require evidence tools before report prose.**

  In the Worker system/auto-chain path, an analysis request must first call `data_list_outputs`, then `data_preview_table` or `data_summarize_output`; preserve existing egress approvals. Render the report as chat Markdown with a compact source-file chip.

- [ ] **Step 4: Verify.**

  ```bash
  ./venv/bin/python -m unittest tests.test_agent_result_files_ux tests.test_agent_c1_tools -v
  node --test app/agent-worker/src/runtimeAdapter.test.mjs
  ```

- [ ] **Step 5: Commit.**

  ```bash
  git add core/agent app/agent-worker/src/runtimeAdapter.mjs app/src/renderer tests
  git commit -m "feat(agent): continue result files into grounded analysis"
  ```

## Task 8: Replace “full catalog passed” with a tiered, reproducible experiment

**Files:**

- Modify: `tests/test_agent_full_catalog_matrix.py`
- Create: `scripts/agent-l2-experience-smoke.py`
- Create: `docs/superpowers/verification/agent-l2-experience-report.schema.json`
- Modify: `docs/superpowers/verification/2026-07-14-agent-full-catalog-experiment.md`
- Test: `tests/test_agent_full_catalog_matrix.py`

**Consumes:** The full adapter catalog, declared safe fixture params, explicit local authenticated-profile prerequisites and a user-confirmed L2 allowlist.

**Produces:** Separate L0/L1 all-catalog evidence and L2 local Chrome evidence; no fake run is labelled a real-site success.

- [ ] **Step 1: Keep the L0/L1 all-catalog test green and make its limits machine-readable.**

  The report must state `execution_kind: "fake_runtime"`, catalog/adaptor counts, parameter fixture source and browser-request event count. Continue to test every task’s search/inspect/run contract, but do not use `__agent_matrix__` values as user-experience proof.

- [ ] **Step 2: Write a failing L2 runner test for preflight and redaction.**

  ```python
  result = run_l2(profile_ready=False, allowlist=["temu/goods_data"])
  assert result["status"] == "blocked"
  assert result["reason"] == "login_required"
  assert "chrome-profile" not in json.dumps(result)
  ```

- [ ] **Step 3: Implement opt-in L2 only.**

  The runner requires `CRAWSHRIMP_AGENT_L2=1`, an explicit task allowlist and current user approval. It performs non-destructive preflight/search/inspect, verifies browser frame + lease interaction, then records one of `passed`, `blocked_login`, `blocked_captcha`, `business_failure` or `agent_failure` with public error code and no secret/private CDP data.

- [ ] **Step 4: Run validation tiers.**

  ```bash
  ./venv/bin/python -m unittest tests.test_agent_full_catalog_matrix -v
  node --test app/agent-worker/src/runtimeAdapter.test.mjs \
    app/agent-worker/test/qualityFixes.test.mjs \
    app/src/renderer/utils/agentWorkbenchState.test.js \
    app/src/renderer/utils/browserViewport.test.js
  cd app && npm run build
  ```

  Run L2 only after Task 4 is complete and the user confirms an authenticated test account/target. Do not claim a `blocked_login` result as a script failure.

- [ ] **Step 5: Commit.**

  ```bash
  git add tests/test_agent_full_catalog_matrix.py scripts docs/superpowers/verification
  git commit -m "test(agent): separate catalog contracts from real Chrome smoke"
  ```

## Final acceptance checklist

- [ ] Existing script: natural language → search → inspect → editable missing parameters/table selection → reapproval → execution on the bound real Chrome → in-app interactive Screencast → result attachment.
- [ ] A normal login/target-not-ready situation is handled without automatically foregrounding Chrome; the user can request a lease and retry. Unsupported OS/verification cases use explicit takeover only.
- [ ] No-match: explore findings are reviewed, then the user deliberately chooses one-off completion or draft/validate/approved installation.
- [ ] Data analysis is grounded in same-session `output_ref` evidence and produces chat prose/report without raw path leakage.
- [ ] Full catalog L0/L1 is green and labelled fake; L2 is user-authorized, repeatable, redacted and clearly distinguishes login/site/business failures from Agent failures.
- [ ] All focused Python/Node tests, Vite build and a rebuilt packaged-resource check pass; no unrelated dirty files are staged.
