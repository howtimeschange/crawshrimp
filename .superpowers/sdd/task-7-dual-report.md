# Task 7 Dual Report: Renderer/API Public DTO Normalization

## Scope

Normalized public DTOs crossing Renderer/API boundaries:

- `app/src/agentEventDto.js`
- `app/src/main.js`
- `core/agent/approvals.py`
- `core/api_server.py`
- Tests in `app/src/agentEventDto.test.js`, `tests/test_agent_api.py`, `tests/test_agent_approvals.py`, and `tests/agent-workbench-navigation.test.js`

Runtime directories were not modified or staged.

## RED

Initial brief command:

```bash
cd app && node --test src/agentEventDto.test.js && cd .. && PYTHONPATH=. python3 -m unittest tests.test_agent_api -v && node --test tests/agent-workbench-navigation.test.js
```

Expected RED stopped at first failure:

- `app/src/agentEventDto.test.js`: `Cannot find module './agentEventDto'`.

Separate RED runs because the chained command stopped early:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_api -v
```

- Failed `test_generic_approval_issue_returns_public_ticket_without_private_binding_or_evidence`.
- `/agent/approvals` returned full private ticket including `nonce`, `browser_binding_id`, `runtime_generation`, `target_generation`, `evidence_hash`, and artifact material.

```bash
node --test tests/agent-workbench-navigation.test.js
```

- Failed on missing `app/src/agentEventDto.js` and diagnostic contract.

## Implementation

- Added `normalizeAgentEventForRenderer()` and `normalizeAgentEventsForRenderer()`.
- Known event types use explicit event/payload allowlists.
- Unknown event types use recursive forbidden-key filtering and clone-safe conversion.
- Forbidden public keys cover tokens, credentials, nonce, raw target ids, CDP/websocket URLs, runtime/target/browser generations, and absolute/path-bearing fields.
- Prototype-pollution keys are always skipped.
- Getter properties are skipped by descriptor inspection instead of invoked.
- Cycles are represented as `"[Circular]"`.
- `BigInt` becomes string, `Error` becomes `{name, message}`, `Date` becomes ISO string.
- Unknown event `Buffer`, typed arrays, functions, symbols, and undefined fields are dropped.
- Approval event screenshot `evidence.bytes` is preserved only through the explicit known `evidence` allowlist as clone-safe binary.
- Main IPC now normalizes agent events after approval evidence protection.
- `open-diagnostic-log` still opens the log/folder but returns only `{ok:true}`.
- Added `ApprovalService.public_ticket()` and used it only for generic `POST /agent/approvals`; stored approval tickets remain full internal records.
- Existing approval consume/decision paths continue using full stored tickets.

## GREEN

Focused GREEN:

```bash
cd app && node --test src/agentEventDto.test.js && cd .. && PYTHONPATH=. python3 -m unittest tests.test_agent_api -v && node --test tests/agent-workbench-navigation.test.js
```

- `app/src/agentEventDto.test.js`: 4/4 passed.
- `tests.test_agent_api`: 19/19 passed.
- `tests/agent-workbench-navigation.test.js`: 9/9 passed.

Adjacent approval/API GREEN:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_api tests.test_agent_approvals -v
```

- 34/34 passed.

Full affected App suite:

```bash
npm --prefix app test
```

- First full run before evidence-byte fix: 402/402 passed.
- Final full run after evidence-byte fix: 403/403 passed.

Full affected Python suite:

```bash
PYTHONPATH=. python3 -m unittest discover tests -v
```

- Final run: 834 tests passed, 1 skipped.

Whitespace gate:

```bash
git diff --check -- app/src/agentEventDto.js app/src/agentEventDto.test.js app/src/main.js core/agent/approvals.py core/api_server.py tests/test_agent_api.py tests/test_agent_approvals.py tests/agent-workbench-navigation.test.js
```

- Passed.

## Security Reasoning

- Renderer event DTOs are now deny-by-default for known event payload fields and recursively sanitized for unknown events.
- Public event surfaces no longer expose nested raw target ids, CDP websocket URLs, runtime/target/browser generations, tokens, credentials, nonce, or paths.
- Opaque `browser_binding_id` is preserved for known renderer events because it is required for the existing browser preview/watch flow and is not raw CDP/target material.
- Generic approval issue responses are public ticket DTOs. Private nonce, binding, generation, evidence hash, artifact hash, and execution fingerprint remain only in the store.
- Diagnostic IPC no longer returns an absolute log path.
- Sanitization is copy-based and does not mutate server-side stored events or approval audit records.

## Self-Review

- Prototype pollution: skips `__proto__`, `prototype`, and `constructor`.
- Getters: skipped via property descriptors, not invoked.
- Cycles: handled with `WeakSet` and `"[Circular]"`.
- BigInt: stringified; `Error`: name/message; `Date`: ISO string.
- Buffer/typed arrays: dropped for unknown events; preserved only for known approval evidence bytes.
- Undefined/functions/symbols: omitted.
- Unknown event usability: public primitive/object/list fields remain unless forbidden.
- Over-redaction: preserved `text`, `message`, `status`, `state`, `progress`, tool ids/names, products/items, approval display fields, and approval evidence.
- Nested arrays: recursively sanitized.
- Internal audit mutation: no store mutation; normalization operates on copied output DTOs.
- Clone exceptions: final DTOs pass `structuredClone()`; fallback JSON roundtrip exists if a future value slips through.

## Commit

- Containing commit: `HEAD` with message `fix(agent): normalize renderer and approval DTOs`.
- Final observed hash is reported from `git log -1` after amend; embedding it here would change the commit hash again.

## Concerns

- Source-contract test in `tests/agent-workbench-navigation.test.js` is intentionally regex-based like neighboring tests; executable DTO behavior is covered by `app/src/agentEventDto.test.js`.

# Task 7 Review Critical Remediation - 2026-07-14

## Scope

Fixed the two Critical review findings:

- Public `GET /agent/turns/{turn_id}/events` now returns public DTOs instead of raw stored worker events.
- Renderer fallback sanitization now catches camelCase and mixed private key variants such as `targetId`, `runtimeGeneration`, `authToken`, `secretPath`, and websocket/CDP aliases.

The internal Gateway/store payload remains full fidelity for audit. Public Renderer/API DTOs remove tokens, credentials, raw target ids, CDP/websocket endpoints, runtime/target/browser generations, nonce-bearing keys, and path-bearing keys.

## RED

Backend public event API regression:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_api -v
```

- Added `test_public_event_api_normalizes_worker_payload_without_mutating_audit_event`.
- RED failure: public event listing included the raw nested worker payload material.
- The same test also asserted the stored event retained private values for audit.

Renderer fallback sanitizer regression:

```bash
cd app && node --test src/agentEventDto.test.js
```

- Added `unknown renderer events remove camelCase and mixed private key variants`.
- RED failure: mixed private keys such as `sessionNonce` and `productPathLabel` survived fallback sanitization.
- Public lookalikes `publicTokenCount` and `publicProductId` were kept to guard against broad over-redaction.

## GREEN

Focused GREEN:

```bash
cd app && node --test src/agentEventDto.test.js
PYTHONPATH=. python3 -m unittest tests.test_agent_api -v
```

- `app/src/agentEventDto.test.js`: 5/5 passed.
- `tests.test_agent_api`: 20/20 passed.

Adjacent GREEN:

```bash
node --test tests/agent-workbench-navigation.test.js && PYTHONPATH=. python3 -m unittest tests.test_agent_api tests.test_agent_approvals -v
```

- JS navigation/API contract tests: 9/9 passed.
- Python agent API/approval tests: 35/35 passed.

Full affected App suite:

```bash
npm --prefix app test
```

- 404/404 passed.

Full Python suite:

```bash
PYTHONPATH=. python3 -m unittest discover tests -v
```

- 835 tests passed, 1 skipped.

Whitespace gate:

```bash
git diff --check -- app/src/agentEventDto.js app/src/agentEventDto.test.js core/api_server.py tests/test_agent_api.py core/agent/event_dto.py
```

- Passed.

## Security Reasoning

- `core/agent/event_dto.py` mirrors the renderer DTO policy for the public API and uses copy-only shaping, so stored Gateway/audit events are not mutated.
- Known event types are allowlisted to preserve public fields such as text, status, progress, tool ids/names, canonical tool names, products/items, approval display fields, and approval evidence.
- Unknown event payloads are recursively sanitized instead of raw-forwarded.
- Key detection canonicalizes mixed spellings by stripping non-alphanumeric characters and lowercasing before checking private key families.
- Token filtering is exact or suffix based, preserving public aggregate fields such as `publicTokenCount`.
- Approval evidence bytes remain covered by the existing known-event path; the new public event API DTO does not alter worker append/storage behavior.

## Commit

- Containing commit: `HEAD` after amend/new commit. Final observed hash is reported from `git log -1` after commit.

## Concerns

- No Windows/Electron manual acceptance was rerun for this remediation because the fix is DTO/API sanitization scoped and covered by focused, adjacent, and full automated suites.

# Task 7 Second Re-Review Remediation - 2026-07-14

## Scope

Fixed the second re-review findings:

- Critical: public `approval_required` events now preserve only the safe fields Main needs to fetch evidence bytes and render approval display copy.
- Important: generic public approval tickets now include public `session_id` while continuing to hide nonce, binding, generation, evidence hash, artifact hash, and execution fingerprint material.

## RED

Backend public approval event and ticket regressions:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_api -v
```

- Added `test_public_approval_event_keeps_evidence_fetch_fields_without_private_material`.
- RED failure: public approval event lacked public `session_id`; approval display/fetch fields were not available from the public API.
- Added `session_id` fidelity assertion to `test_generic_approval_issue_returns_public_ticket_without_private_binding_or_evidence`.
- RED failure: generic `POST /agent/approvals` public ticket omitted `session_id`.

Main/DTO integration regression:

```bash
cd app && node --test src/agentEventsMain.test.js
```

- Added `main approval protection fetches evidence bytes from public API approval event and returns renderer-safe payload`.
- RED failure: the testable Main protection module did not exist yet.
- First GREEN attempt caught a real leak: private `evidence_hash` was repackaged as `payload.evidence.artifact_hash`; removed it before final GREEN.

## GREEN

Focused GREEN:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_api -v
cd app && node --test src/agentEventsMain.test.js src/agentEventDto.test.js
```

- `tests.test_agent_api`: 21/21 passed.
- Main/renderer DTO tests: 6/6 passed.

Adjacent GREEN:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_api tests.test_agent_approvals tests.test_browser_runtime_service -v
node --test app/src/agentEventsMain.test.js app/src/agentEventDto.test.js app/src/renderer/utils/agentWorkbenchState.test.js tests/agent-workbench-navigation.test.js
```

- Python API/approval/runtime tests: 53/53 passed.
- JS Main/DTO/workbench tests: 30/30 passed.

Full App suite:

```bash
npm --prefix app test
```

- 405/405 passed.

Full Python suite:

```bash
PYTHONPATH=. python3 -m unittest discover tests -v
```

- 836 tests passed, 1 skipped.

## Security Reasoning

- Python public approval event DTOs use a separate approval allowlist: `session_id`, display copy, `scope`, `url`, `captured_at`, risk, tool labels, and `approval_id` are public; binding ids, evidence hashes/URLs, generations, target ids, nonce, and execution fingerprints remain private.
- Main now owns evidence-byte hydration in `app/src/agentEventsMain.js`: it fetches by `approval_id + session_id`, strips `session_id`, strips public evidence URLs, strips binding ids, and never forwards evidence/artifact hashes to Renderer.
- Renderer DTO approval allowlist mirrors the public display fields and evidence bytes path without reopening generic approval binding exposure.
- `ApprovalService.public_ticket()` exposes `session_id` for correlation while stored tickets retain private nonce/binding/evidence material.

## Commit

- Containing commit: `HEAD` after amend. Final observed hash is reported from `git log -1` after commit.

## Concerns

- No Windows/Electron manual acceptance was rerun for this remediation; coverage is automated API, Main DTO, renderer/workbench, full app, and full Python suites.

# Task 7 Final Evidence Sub-DTO Remediation - 2026-07-14

## Scope

Fixed the remaining Critical finding: approval `payload.evidence` is now a dedicated sub-DTO in both Python public API shaping and JS renderer DTO shaping.

Allowed evidence fields are only:

- `mime`
- `bytes`
- `url`
- `captured_at`
- `message`
- `evidence_unavailable`

Nested `artifact_hash`, `evidence_hash`, `evidence_url`, paths, websocket/CDP fields, browser binding ids, target ids, generations, nonce, tokens, credentials, and API keys are dropped from public API and Renderer DTO output.

## RED

Python public API evidence poison regression:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_api -v
```

- Extended `test_public_approval_event_keeps_evidence_fetch_fields_without_private_material` with poisoned nested `payload.evidence`.
- RED failure: public API preserved nested `artifact_hash`, `evidence_hash`, `evidence_url`, and `browser_binding_id` under `payload.evidence`.
- The same test asserts the stored audit row still retains nested private evidence values.

JS renderer evidence poison regression:

```bash
cd app && node --test src/agentEventDto.test.js
```

- Extended `approval events keep screenshot evidence bytes while removing private evidence fields` with nested evidence poison.
- RED failure: Renderer DTO preserved `payload.evidence.artifact_hash`.

## GREEN

Focused GREEN:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_api -v
cd app && node --test src/agentEventDto.test.js src/agentEventsMain.test.js
```

- `tests.test_agent_api`: 21/21 passed.
- JS DTO/Main evidence tests: 6/6 passed.

Adjacent GREEN:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_api tests.test_agent_approvals tests.test_browser_runtime_service -v
node --test app/src/agentEventDto.test.js app/src/agentEventsMain.test.js app/src/renderer/utils/agentWorkbenchState.test.js tests/agent-workbench-navigation.test.js
```

- Python API/approval/runtime tests: 53/53 passed.
- JS DTO/Main/workbench tests: 30/30 passed.

Full App suite:

```bash
npm --prefix app test
```

- 405/405 passed.

Full Python suite:

```bash
PYTHONPATH=. python3 -m unittest discover tests -v
```

- 836 tests passed, 1 skipped.

## Security Reasoning

- `core/agent/event_dto.py` now uses `PUBLIC_EVIDENCE_KEYS` and `_pick_public_evidence()` instead of generic recursive cloning for evidence.
- `app/src/agentEventDto.js` now uses `PUBLIC_EVIDENCE_KEYS` and `pickPublicEvidence()` instead of generic recursive cloning for evidence.
- Evidence bytes, URL, captured time, user-facing message, MIME, and unavailable state remain clone-safe and available for the approval card.
- Stored audit events are not mutated; the Python regression verifies private nested evidence hashes remain in the store while public output drops them.

## Commit

- Containing commit: `HEAD` after amend. Final observed hash is reported from `git log -1` after commit.

## Concerns

- No Windows/Electron manual acceptance was rerun; this final remediation is covered by executable API, DTO, Main evidence bytes, workbench, full app, and full Python suites.

# Task 7 Unknown Event Evidence Hash Fallback Remediation - 2026-07-14

## Scope

Fixed the latest Critical finding from `task-7-review.md`: generic unknown-event fallback sanitization now rejects canonical `evidence_hash` and `artifact_hash` spellings after normalization, so `evidencehash` and `artifacthash` cannot survive as public API or Renderer DTO fields.

## RED

Python public API unknown-event regression:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_api -v
```

- Added `test_public_unknown_event_drops_evidence_hashes_without_mutating_audit_event`.
- RED failure: nested unknown-event `evidence_hash` and `artifact_hash` survived public API output.
- The regression also verifies the stored audit row keeps the original private hash fields and values.

JS renderer unknown-event regression:

```bash
cd app && node --test src/agentEventDto.test.js
```

- Extended the unknown renderer fallback regression with top-level, nested, and `payload.evidence` hash poison.
- RED failure: `result.payload.evidence_hash` was still `sha256:unknown-evidence-private`.

## GREEN

Focused GREEN:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_api -v
cd app && node --test src/agentEventDto.test.js src/agentEventsMain.test.js
```

- `tests.test_agent_api`: 22/22 passed.
- JS DTO/Main evidence tests: 6/6 passed.

Adjacent GREEN:

```bash
node --test app/src/agentEventDto.test.js app/src/agentEventsMain.test.js app/src/renderer/utils/agentWorkbenchState.test.js tests/agent-workbench-navigation.test.js
PYTHONPATH=. python3 -m unittest tests.test_agent_api tests.test_agent_approvals tests.test_browser_runtime_service -v
```

- JS DTO/Main/workbench tests: 30/30 passed.
- Python API/approval/runtime tests: 54/54 passed.

Full App suite:

```bash
npm --prefix app test
```

- 405/405 passed.

Full Python suite:

```bash
PYTHONPATH=. python3 -m unittest discover tests -v
```

- 837 tests passed, 1 skipped.

## Security Reasoning

- `core/agent/event_dto.py` and `app/src/agentEventDto.js` now reject normalized `evidencehash` and `artifacthash` keys in the generic public-key matcher.
- This closes the unknown-event fallback path without weakening stored audit fidelity; the Python regression confirms private hash fields remain in the stored event while public output strips them.
- The dedicated approval evidence sub-DTO path remains executable-tested through the Main evidence bytes flow: evidence is fetched by `approval_id + session_id`, Renderer receives `payload.evidence.bytes`, URL/time display fields stay public where intended, and private hash material remains absent.

## Commit

- Containing commit: `HEAD` after amend. Final observed hash is reported from `git log -1` after commit.

## Concerns

- No Windows/Electron manual acceptance was rerun for this final hash fallback remediation; automated API, DTO, Main evidence bytes, workbench, full app, and full Python suites passed.

# Task 7 Unknown Event Evidence Hash Variant Remediation - 2026-07-14

## Scope

Fixed the latest variant Critical finding: unknown-event fallback sanitization now rejects normalized keys containing unambiguous `evidencehash` or `artifacthash`, including suffix/mixed variants such as `evidenceHashValue`, `artifactHashValue`, `evidence_hash_ref`, and `ArtifactHashRef`.

## RED

Python public API unknown-event variant regression:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_api -v
```

- Extended `test_public_unknown_event_drops_evidence_hashes_without_mutating_audit_event` with top-level, nested, and `payload.evidence` hash suffix/mixed variants.
- RED failure: public API preserved nested `evidence_hash_ref` and `ArtifactHashRef` under the unknown-event payload.
- The regression continues to verify benign fields survive and the stored audit row retains the private original hash values.

JS renderer unknown-event variant regression:

```bash
cd app && node --test src/agentEventDto.test.js
```

- Extended the unknown renderer fallback regression with top-level, nested, and `payload.evidence` suffix/mixed hash variants.
- RED failure: Renderer DTO preserved `payload.evidence.evidenceHashRef` and `payload.evidence.artifact_hash_ref`.

## GREEN

Focused GREEN:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_api -v
cd app && node --test src/agentEventDto.test.js src/agentEventsMain.test.js
```

- `tests.test_agent_api`: 22/22 passed.
- JS DTO/Main evidence tests: 6/6 passed.

Adjacent GREEN:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_api tests.test_agent_approvals tests.test_browser_runtime_service -v
node --test app/src/agentEventDto.test.js app/src/agentEventsMain.test.js app/src/renderer/utils/agentWorkbenchState.test.js tests/agent-workbench-navigation.test.js
```

- Python API/approval/runtime tests: 54/54 passed.
- JS DTO/Main/workbench tests: 30/30 passed.

## Security Reasoning

- `core/agent/event_dto.py` and `app/src/agentEventDto.js` now reject any normalized public key containing `evidencehash` or `artifacthash`, closing exact, camelCase, snake_case, and suffix/ref variants in generic unknown-event fallback cloning.
- Stored internal audit rows remain full-fidelity; the Python regression asserts the private hash values remain in storage after public API output strips them.
- The dedicated approval evidence sub-DTO remains separately allowlisted to safe display fields only and the Main evidence bytes path remains covered by executable DTO/Main tests.

## Commit

- Containing commit: `HEAD` after amend. Final observed hash is reported from `git log -1` after commit.

## Concerns

- No Windows/Electron manual acceptance was rerun for this variant-only remediation; focused API/DTO/Main and adjacent API/approval/runtime/workbench suites passed.
