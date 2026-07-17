Task 4 report: complete onboarding state machine

Status: DONE

Implementation summary:
- Added `core/agent/onboarding.py` with `OnboardingCoordinator.snapshot(turn_id)` derived from persisted explore binding events, persisted completed tool calls, persisted `capability_match_summary`, and persisted explore review state.
- Removed the old `browser.observe` and zero-hit `scripts.search` direct review start paths. Successful `browser.observe`, `knowledge.search`, and `scripts.search` completions now converge through `AgentService.record_onboarding_progress`.
- Enforced ordered readiness: active turn-owned explore binding event, completed `browser.observe` -> `knowledge.search` -> `scripts.search`, and Gateway `capability_match_summary`.
- Full match now persists a reuse recommendation with no `one_off` / `solidify` choices. Partial/no-match expose explicit choices only after readiness.
- `choose_explore_review` is idempotent for duplicate same choices and rejects unavailable choices.
- `solidify` now requires both `development_zone=True` and trust mode `developer_workspace` or `trusted_project`.
- Added `AuthorCapabilities.discard_artifact(session_id, artifact_ref) -> bool` for owner-scoped, idempotent cleanup of uninstalled artifacts without deleting installed adapters.
- Terminal cleanup now discards uninstalled author artifacts before explore binding release, worker token revocation, attachment cleanup, and exactly-one OpsReview/evidence-chain backfill.
- `soul_policy` and OpsReview now read coordinator snapshot for onboarding completion evidence instead of relying on memory/Worker progress events.

TDD evidence:
- RED: `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_onboarding_pipeline tests.test_agent_author_tools tests.test_agent_turn_lifecycle -v`
  - Result: 53 tests run, 7 errors.
  - Expected failures: 5 missing `AgentService.record_onboarding_progress` / `onboarding_snapshot` errors; 2 missing `AuthorCapabilities.discard_artifact` errors.
- GREEN: `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_onboarding_pipeline tests.test_agent_author_tools tests.test_agent_turn_lifecycle tests.test_agent_goal_plan_review tests.test_agent_api -v`
  - Result: 96 tests run, OK.
- GREEN: `node --test app/agent-worker/src/runtimeAdapter.test.mjs`
  - Result: 27 tests, 27 pass.
- Adjacent regression: `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_browser_binding tests.test_agent_capability_graph tests.test_agent_policy tests.test_agent_event_dto -v`
  - Result: 41 tests run, OK.

Changed files:
- Created `core/agent/onboarding.py`.
- Modified `core/agent/service.py`, `core/agent/soul_policy.py`, `core/agent/review.py`, `core/agent/capabilities/author.py`.
- Modified tests: `tests/test_agent_onboarding_pipeline.py`, `tests/test_agent_author_tools.py`, `tests/test_agent_turn_lifecycle.py`, `tests/test_agent_goal_plan_review.py`.

Planned-list deviations:
- `core/agent/review.py` was modified so OpsReview uses the same authoritative onboarding snapshot as completion gating.
- `core/agent/tool_registry.py` and `app/agent-worker/src/runtimeAdapter.test.mjs` did not require edits; existing worker Gateway-match behavior remained covered by the requested Node test.

Pre-commit checks:
- `git diff --check`: clean.
- `git rev-parse HEAD`: `98f652d85b151a70e59cc59ceb50348afed60b9a`.
- `git reflog -5 --date=iso`: latest HEAD remained the requested base commit before staging.
- Process check: an existing Electron process was present from `/Users/xingyicheng/Documents/crawshrimp`, not this worktree; this task did not start browser/Electron/L2.
- Protected untracked docs preserved:
  - `docs/superpowers/plans/2026-07-17-crawshrimp-general-agent-authoritative-lifecycle.md`
  - `docs/superpowers/verification/2026-07-17-crawshrimp-general-agent-spec-gap-handoff.md`

Concerns:
- Active explore binding readiness is inferred from persisted Task 3 binding events (`explore_binding_acquired` without matching release/block), consistent with the preflight's persisted-state boundary. No live browser runtime was queried.

---

Task 4 review fixes

Status: DONE

Findings addressed:
- Reordered `choose_explore_review` validation so persisted review/session/turn ownership is checked before duplicate same-choice idempotent replay.
- Sealed direct review-start bypasses: `start_explore_review` now requires an internal coordinator-ready proof, and legacy `_record_explore_observation` no longer creates a review when no authoritative review exists.
- `ensure_capability_match()` now calls `record_onboarding_progress()` after idempotently appending the Gateway-owned match summary, so a late match converges an already-complete tool chain exactly once.
- Minor addressed: explore binding release/block checks are sequence-aware and only consider release/block events after the latest acquisition event.

RED:
- `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_onboarding_pipeline -v`
  - Result: 11 tests run, 4 failures.
  - Expected failing tests:
    - `test_duplicate_choice_revalidates_session_ownership_before_idempotent_return`
    - `test_direct_start_explore_review_cannot_bypass_onboarding_readiness`
    - `test_late_capability_match_converges_onboarding_once`
    - `test_latest_acquisition_after_release_is_active_for_readiness`

GREEN:
- `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_onboarding_pipeline -v`
  - Result: 11 tests run, OK.
- `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_onboarding_pipeline tests.test_agent_author_tools tests.test_agent_turn_lifecycle -v`
  - Result: 58 tests run, OK.
- `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_goal_plan_review tests.test_agent_api tests.test_agent_browser_binding tests.test_agent_capability_graph -v`
  - Result: 70 tests run, OK.
- `node --test app/agent-worker/src/runtimeAdapter.test.mjs`
  - Result: 27 tests, 27 pass.

Self-review:
- Protected untracked docs remained unstaged.
- No services, browser, Electron, L2, push, merge, or PR were started/performed.
- The only test-only internal proof use is the sanitizer unit case for `start_explore_review(..., _coordinator_ready=True)`; public/default direct calls are covered as rejected.
