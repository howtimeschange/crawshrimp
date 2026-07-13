### STATUS

SUCCESS - real-window handoff no longer depends on an active Screencast watch.

### Root Cause Chain

- `browser:open-real-window` used `BrowserMediaManager.beginHandoff()`.
- `beginHandoff()` treated the active Screencast subscription as the ownership proof.
- Collapsed/no-watch/stopped-watch states have no active subscription, so valid handoff requests failed before the Gateway could validate the binding.
- The authoritative validation already belongs to the main-token Gateway `real-window-handoff` route, which validates exact binding/generation and returns private target metadata only to Main.

### RED / GREEN

- RED command 1: `cd app && node --test src/browserMediaManager.test.js && cd .. && node --test tests/browser-screencast-ipc.test.js`
  - Result: failed in `src/browserMediaManager.test.js`.
  - Count: 15 pass, 4 fail.
- RED command 2: `node --test tests/browser-screencast-ipc.test.js`
  - Result: failed in `main exposes watch IPC only through secure trusted handlers`.
  - Count: 2 pass, 1 fail.
- GREEN command 1: `cd app && node --test src/browserMediaManager.test.js && cd .. && node --test tests/browser-screencast-ipc.test.js`
  - Result: pass.
  - Count: 19 pass + 3 pass.

### Security Boundary

- Renderer trust is only a source gate: Main rejects untrusted or destroyed `senderFrame` before requesting handoff.
- Renderer trust does not authorize a binding or target.
- Binding authority remains the Gateway main-token `POST /browser/bindings/{bindingId}/real-window-handoff` route.
- Main activates only the exact private CDP target returned by Gateway.
- Main returns only `{ ok, browser_binding_id, pause_status }`; private bootstrap fields stay private.
- Screencast cleanup is optional and post-success only; it stops only the matching active subscription for the same binding and sender.

### Changes

- Added `BrowserMediaManager.stopMatchingActiveWatch()` for optional post-handoff media cleanup.
- Hardened `BrowserMediaManager.assertTrusted()` against destroyed sender frames.
- Replaced `beginHandoff()` / `consumeHandoffLease()` usage in `browser:open-real-window` with trusted sender gate -> Gateway handoff -> exact target activation -> matching active watch cleanup.
- Updated focused tests for no-watch/stopped/mismatched-active positive paths and destroyed/untrusted negative paths.

### Commit

fix(browser): allow handoff without active screencast

The final commit hash is reported in the handoff response because embedding it here would change the commit hash.

### Concerns

- Focused tests are green. No live Electron/manual browser validation was run for this subtask.
