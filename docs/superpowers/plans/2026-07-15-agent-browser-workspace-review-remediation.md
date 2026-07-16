# Agent Browser Workspace Code Review Remediation Plan

**Date:** 2026-07-15

**Branch:** `codex/agent-browser-workspace`

**Worktree:** `/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace`

**Reviewed HEAD:** `a916a8db1f087611d262552c915b39685c79e088`

**Goal:** Close every validated P1/P2 finding from the full branch review while preserving the Gateway/browser trust boundaries, making every behavior change through a witnessed RED → minimal GREEN cycle, and keeping real business L2 execution out of this remediation run.

**Architecture:** Natural-language planning must fail closed on negated approval and route only from explicit platform/action evidence. Managed Chrome identity must be proved from exact argv flags. Browser takeover state must travel through explicit public DTO fields, while session, target, CDP, profile, and token authority remain server-owned. Human-control leases and screencast/input resources must have deterministic expiry and handoff cleanup. Build/L2 reports must prove the behavior they claim rather than infer it from UI limits or preflight success.

## Validated findings

| ID | Priority | Finding | Required outcome |
| --- | --- | --- | --- |
| F1 | P1 | `intentPlanner` treats “先不要执行/不要继续/可以不执行吗” as `allow_once`. | Negated execution language never authorizes continuation. |
| F2 | P1 | Planner/search/broker route MOP/Vipshop/TikTok/Semir download requests to unrelated adapters/tasks. | Explicit platform and action/object evidence selects the intended capability. |
| F3 | P1 | Managed Chrome process verification uses command-line substring matching. | Port and profile are parsed as exact flags and compared exactly. |
| F4 | P1 | Browser UI drops `session_id`; production failures do not carry a reachable `takeover_reason`. | Both human-control entry points receive the allowlisted binding/session/reason data they require. |
| F5 | P1 | Expired control leases leave bindings permanently `human_controlled`; Renderer-owner cleanup relies on nonexistent `WebFrameMain.id`. | Expiry restores a reusable paused binding and cleanup uses real Electron frame identity. |
| F6 | P1 | Build gate mistakes the 24-tab display limit for the 2-run Browser concurrency budget. | Gate validates `RunConcurrency(global_limit=2)` directly. |
| F7 | P2 | Wheel relay calls nonexistent `Input.dispatchWheelEvent`. | Wheel uses CDP `Input.dispatchMouseEvent` with `type: mouseWheel`. |
| F8 | P2 | Real-window handoff leaves Screencast, MessagePort, and input lease/session alive. | Successful handoff releases all preview/input resources for that binding. |
| F9 | P2 | `app/package.json` omits Worker source and Renderer component tests. | Default app test command discovers both suites. |
| F10 | P2 | L2 can report `passed` without `scripts.run`, terminal success, or result files. | `passed` proves an explicitly authorized end-to-end execution and artifacts. |
| D1 | Delivery | Tracked `scripts.py` imports untracked `script_profiles.py`. | Required source/test/schema/runner files remain visible in the delivery audit. |
| D2 | Delivery | Profile matrix runner never applies its JSON Schema. | Runner loads the adjacent schema and rejects invalid reports. |

## Global execution constraints

- Execute serially in this worktree and this session; do not start subagents.
- Preserve all pre-existing tracked and untracked changes. Never clean, reset, or overwrite unrelated work.
- Treat `.crawshrimp-dev*`, `.electron-user-data-*`, build output, and live adapter copies as runtime evidence, not delivery source.
- For every behavior change: add the smallest regression first, run it and confirm the expected assertion failure, then change production code and rerun to GREEN.
- Do not run a real-site or business-mutating L2. Only repair the L2 runner/schema and exercise it with fake clients/fixtures.
- Do not expose CDP endpoints, target ids, profile paths, process ids, worker tokens, or credentials through public DTOs/UI/log fixtures.
- Do not push, merge, open a PR, or stage the mixed dirty worktree without explicit user instruction.

## Task 1: Make negated approval fail closed

**Files**

- Modify: `app/agent-worker/src/intentPlanner.test.mjs`
- Modify: `app/agent-worker/src/intentPlanner.mjs`

**RED**

Add table-driven cases proving each of the following does not return `allow_once`: `先不要执行`, `不要继续`, `不执行`, `别执行`, `可以不执行吗`, and a negated phrase containing an otherwise-positive token such as `好的，但先不要执行`.

Run:

```bash
cd app
node --test agent-worker/src/intentPlanner.test.mjs
```

Expected RED: at least the current `先不要执行` family returns `allow_once`.

**GREEN**

Introduce a small execution-negation predicate and evaluate it before all positive continuation/approval patterns. Keep ambiguous text in the existing non-authorizing path; do not add new implicit approval synonyms.

Rerun the focused test and the Worker source suite.

## Task 2: Correct Planner → Search → Broker routing

**Files**

- Modify: `app/agent-worker/src/intentPlanner.test.mjs`
- Modify: `app/agent-worker/src/intentPlanner.mjs`
- Modify: `app/agent-worker/src/capabilityBroker.test.mjs`
- Modify: `app/agent-worker/src/capabilityBroker.mjs`
- Modify: `tests/test_agent_script_catalog.py`
- Modify: `core/agent/capabilities/scripts.py`

**RED**

Add end-to-end routing fixtures for:

| Query | Required adapter/task |
| --- | --- |
| `MOP 云盘下载文件夹` | `mop-ops-assistant/cloud_folder_download` |
| `唯品会导出商品数据` | `vipshop-ops-assistant` capability with export/download product-data evidence |
| `抖音下载商品数据` | `tiktok-ops-assistant` capability, never `temu` |
| `用森马云盘批量下载商品图` | `semir-cloud-drive/batch_image_download`, never `batch_ai_generate` |

Prove separately that planner platform classification does not infer Semir from generic `云盘`, or Temu from generic `商品数据`. Prove Python search retains the user’s `导出/下载` action terms strongly enough to rank exact action matches.

Run:

```bash
cd app
node --test agent-worker/src/intentPlanner.test.mjs agent-worker/src/capabilityBroker.test.mjs
cd ..
./venv/bin/python -m unittest tests.test_agent_script_catalog -v
```

Expected RED: the four reviewed queries reproduce the wrong platform/task ranking.

**GREEN**

- Classify a platform only from explicit names/aliases; remove generic `云盘` and `商品数据` aliases.
- Add explicit aliases for MOP, Vipshop, TikTok/Douyin, Semir, and Temu without overlapping generic nouns.
- Tokenize Chinese requests into platform, action, and object evidence; do not discard `下载` or `导出` as noise.
- In the broker, penalize capabilities whose generation/upload actions were not requested, so a download request cannot win on platform match alone.
- Preserve profile-backed matching and existing partial/no-match semantics.

Rerun all three focused suites plus `scripts/agent-script-routing-dry-run.mjs` as a non-mutating integration check.

## Task 3: Prove Managed Chrome identity from exact argv flags

**Files**

- Modify: `app/src/managedChrome.test.js`
- Modify: `app/src/managedChrome.js`
- Modify: `tests/test_browser_runtime_service.py`
- Modify: `core/browser_workspace/service.py`

**RED**

For both Node and Python, add cases for:

- valid `--remote-debugging-port=9222` and `--user-data-dir=/exact/profile`;
- valid split-argument forms `--remote-debugging-port 9222` and `--user-data-dir /exact/profile`;
- reject port `92220`;
- reject `/exact/profile-other`;
- reject an unrelated argument whose value merely contains the expected profile;
- reject a missing profile or port flag;
- preserve normalized exact path equality across supported path separators/case rules.

Run:

```bash
cd app
node --test src/managedChrome.test.js
cd ..
./venv/bin/python -m unittest tests.test_browser_runtime_service -v
```

Expected RED: substring collision cases are accepted.

**GREEN**

Parse command lines into argv tokens, extract only exact `--flag=value` or `--flag value` occurrences, require an integer port equal to 9222, and compare normalized profile paths for equality. Keep the existing absolute override/symlink restrictions and fail closed when parsing is ambiguous.

## Task 4: Carry session and takeover reason through the public UI chain

**Files**

- Modify: `tests/test_agent_approval_orchestration.py` or a narrower Gateway failure test
- Modify: `core/agent/service.py`
- Modify: `core/agent/event_dto.py`
- Modify: `app/src/renderer/utils/browserWorkspaceState.test.js`
- Modify: `app/src/renderer/utils/browserWorkspaceState.js`
- Modify: `tests/agent-workbench-navigation.test.js`
- Modify: `app/src/renderer/views/AgentWorkbench.vue`
- Verify: `app/src/renderer/components/BrowserViewport.vue`

**RED**

- Prove a captcha/known human-verification terminal failure emits only an allowlisted `takeover_reason` enum.
- Prove event DTO sanitization retains that enum and drops arbitrary values/internal metadata.
- Prove `normalizeRunFailure` and binding normalization retain `session_id` and `takeover_reason`.
- Prove `extractBrowserBindings` copies the actual binding session id rather than deriving or omitting it.
- Prove target/CDP/profile/token fields remain absent.

Run:

```bash
./venv/bin/python -m unittest tests.test_agent_approval_orchestration -v
node --test app/src/renderer/utils/browserWorkspaceState.test.js tests/agent-workbench-navigation.test.js
```

Expected RED: `session_id` and/or the production `takeover_reason` disappear before `BrowserViewport` can authorize control.

**GREEN**

Define one shared conceptual allowlist of public takeover reasons (implemented in each language at its trust boundary). Generate a fixed reason for known captcha/human-verification failures, sanitize it in the Python event DTO, retain it in Renderer failure/binding state, and copy only the real session/reason fields into the viewport binding. Do not widen the binding DTO to internal browser identity.

## Task 5: Recover expired leases, fix owner identity, and use valid wheel CDP

**Files**

- Modify: `tests/test_browser_binding_store.py`
- Modify: `core/browser_workspace/store.py`
- Modify: `app/src/browserMediaManager.test.js`
- Modify: `app/src/browserMediaManager.js` if sender comparison is centralized there
- Modify: `tests/browser-screencast-ipc.test.js`
- Modify: `app/src/main.js`
- Modify: `app/src/browserInputRelay.test.js`
- Modify: `app/src/browserInputRelay.js`
- Modify: `tests/test_browser_input_relay.py`
- Modify: `core/browser_workspace/service.py`

**RED**

- Seed a `human_controlled` binding with an expired lease and prove both lease lookup and a new lease request restore/reuse it as `paused` atomically.
- Prove an active lease keeps `human_controlled` and still blocks a second owner.
- Prove window/frame cleanup distinguishes Electron frames using stable real fields (`processId`/`routingId`, with `frameTreeNodeId` fallback) and never reads `.id`.
- Prove a wheel payload relays `Input.dispatchMouseEvent` with `type: mouseWheel`, `deltaX`, `deltaY`, and validated coordinates.
- Prove `Input.dispatchWheelEvent` is rejected at the Gateway allowlist.

Run:

```bash
./venv/bin/python -m unittest tests.test_browser_binding_store tests.test_browser_input_relay -v
cd app
node --test src/browserMediaManager.test.js src/browserInputRelay.test.js
cd ..
node --test tests/browser-screencast-ipc.test.js
```

Expected RED: expired state remains stuck, `.id` ownership is unprovable, and wheel uses a nonexistent CDP method.

**GREEN**

- Add one transactional expired-lease reaper that deletes expired leases and changes only lease-less `human_controlled` bindings to `paused`; call it from current-lease lookup and lease issuance.
- Pass the real `event.senderFrame` into lifetime cleanup and compare sender frames by supported Electron identity fields.
- Translate wheel input to `Input.dispatchMouseEvent`/`mouseWheel`; align the Python method allowlist and parameter validation.

## Task 6: Clean up every resource after real-window handoff

**Files**

- Modify: `app/src/browserMediaManager.test.js`
- Modify: `app/src/browserMediaManager.js` if a binding-scoped input cleanup helper is needed
- Modify: `tests/browser-screencast-ipc.test.js`
- Modify: `app/src/main.js`
- Modify: `tests/browser-workspace-ui.test.js`
- Modify: `app/src/renderer/components/BrowserViewport.vue`

**RED**

Prove that only after Gateway pause and exact-target activation both succeed, `browser:open-real-window`:

1. stops the matching active watch and closes its MessagePort;
2. closes/releases the binding’s Main-owned CDP input session/control lease;
3. causes Renderer to clear local active-watch/port state;
4. does not clean up a mismatched binding/sender;
5. leaves the watch intact if pause or target activation fails.

Run:

```bash
cd app
node --test src/browserMediaManager.test.js
cd ..
node --test tests/browser-screencast-ipc.test.js tests/browser-workspace-ui.test.js
```

Expected RED: target activation succeeds while watch/input resources remain live.

**GREEN**

Perform binding-scoped cleanup in Main immediately after successful activation and have Renderer call `stopActiveWatch` after the handoff returns. Replace brittle regex-distance assertions with behavior-focused or narrower structural checks. Preserve the rule that failed handoff does not destroy the current preview.

## Task 7: Make CI discover the tests and validate the real contracts

**Files**

- Modify: `app/package.json`
- Modify: `app/scripts/agent-build-gates.test.js`
- Modify: `app/scripts/agent-build-gates.js`
- Modify: `tests/test_agent_script_profiles.py`
- Modify: `scripts/agent-script-capability-profile-matrix.py`
- Verify delivery: `core/agent/capabilities/script_profiles.py`
- Verify delivery: `docs/superpowers/verification/agent-script-capability-profile-report.schema.json`

**RED**

- Prove the default app test command includes `src/renderer/components/*.test.js` and `agent-worker/src/*.test.mjs`.
- Change the build-gate fixture so a 24-item task strip is irrelevant, while a `RunConcurrency` limit other than 2 fails.
- Generate an intentionally invalid profile matrix report and prove the runner/test rejects it against the adjacent Draft 2020-12 schema.

Run:

```bash
cd app
node --test scripts/agent-build-gates.test.js
cd ..
./venv/bin/python -m unittest tests.test_agent_script_profiles -v
```

Expected RED: the test command/gate/schema checks do not cover the stated contracts.

**GREEN**

- Extend `app/package.json` test globs without double-running existing suites.
- Gate on the actual `RunConcurrency(global_limit=2)` construction/contract and remove the `AgentTaskStrip` display-limit proxy.
- Load `agent-script-capability-profile-report.schema.json` with `Draft202012Validator`, validate before writing/claiming success, and report actionable schema paths.
- Keep `script_profiles.py`, its tests, runner, and schema visible as required source deliverables in final status.

## Task 8: Make L2 `passed` mean end-to-end success

**Files**

- Modify: `tests/test_agent_full_catalog_matrix.py`
- Modify: `scripts/agent-l2-experience-smoke.py`
- Modify: `docs/superpowers/verification/agent-l2-experience-report.schema.json`
- Modify if required: `docs/superpowers/verification/2026-07-14-agent-full-catalog-experiment.md`

**RED**

Using only fake clients/fixtures, prove:

- preflight/search/inspect/lease success without execute opt-in cannot yield `passed`;
- execute opt-in without a `scripts.run` call cannot yield `passed`;
- a nonterminal, failed, or timed-out run cannot yield `passed`;
- terminal success with empty `result_files` cannot yield `passed`;
- only explicit execute opt-in + `scripts.run` + terminal success + nonempty `result_files` + required event evidence can yield `passed`.

Run:

```bash
./venv/bin/python -m unittest tests.test_agent_full_catalog_matrix -v
```

Expected RED: the current preflight-only runner can emit `status: passed`.

**GREEN**

- Add an independent CLI execute opt-in; the environment preflight flag alone is insufficient.
- Accept task parameters through a bounded JSON input and add a bounded terminal polling timeout.
- Record explicit evidence fields for the run call, run reference, terminal state, required events, and sanitized result-file summaries.
- Without execute opt-in, report a non-passing preflight/blocked outcome defined by the schema.
- Validate the final report against the L2 schema before writing it.
- Do not invoke the runner against the real local browser/backend during this remediation.

## Final validation and delivery audit

After every focused suite is GREEN, run in this order:

```bash
./venv/bin/python -m unittest discover -s tests -p 'test*.py' -q
cd app && npm test
cd app && node --test agent-worker/src/*.test.mjs
node --test tests/*.test.js app/src/*.test.js app/src/renderer/utils/*.test.js app/src/renderer/components/*.test.js
cd app && node scripts/agent-build-gates.js
./venv/bin/python scripts/agent-script-capability-profile-matrix.py
git diff --check
git status --short --branch --untracked-files=all
```

Acceptance requires:

- all focused regression suites pass;
- full Python and both Node surfaces pass with no unexplained failure;
- app default test command demonstrably runs Worker source and Renderer component tests;
- build gate validates two concurrent Browser Runs, not tab display count;
- both profile and L2 report schemas are exercised by tests;
- no real business L2 was run;
- final report separates pre-existing dirty files, remediation changes, required untracked deliverables, and runtime-only trees.
