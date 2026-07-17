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
- Superseded by the second review fix wave below: the test-only `_coordinator_ready` proof was removed entirely.

---

Task 4 second review fix wave

Status: DONE

Findings addressed:
- Every Gateway `author.draft_adapter`, `author.validate_adapter`, and `author.install_adapter` dispatch now requires a turn-owned persisted explore review in `reviewing_adapter` with `choice=solidify`, `development_zone=True`, and trust mode `developer_workspace` or `trusted_project`. Install rechecks the same authorization immediately before the approved copy side effect.
- Removed the `_coordinator_ready` parameter. `start_explore_review()` now derives readiness, the authoritative `scripts.search` tool call, choices, and reuse recommendation from the persisted onboarding snapshot.
- Preserved Worker bootstrap's early Gateway capability match while adding a distinct Gateway-owned post-`scripts.search` confirmation summary. Onboarding accepts only a confirmation bound to the ordered completed search call.
- Reuse completion now requires a persisted explore review. A computed `recommendation=reuse` with no review no longer lets settle/crash paths claim success.
- Artifact cleanup now compares the drafted artifact hash with the installed adapter hash, so an older adapter with the same `adapter_id` but different content no longer protects an uninstalled draft from cleanup.
- Repaired `scripts/agent-experience-chain-dry-run.py` so both one-off and solidify scenarios build persisted binding/observe/knowledge/search evidence and let the authoritative coordinator create the review; there is no direct unready review start.
- Kept adapter install copy-only, no-overwrite, allow-once approval, and post-approval artifact hash revalidation unchanged.
- Left Worker provider execution/bootstrap material unchanged as explicitly out of Task 4 scope.

RED evidence:
- `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_onboarding_pipeline tests.test_agent_author_tools.AgentAuthorToolTests.test_discard_artifact_removes_new_hash_when_older_same_id_is_installed tests.test_agent_author_tools.AgentExploreChoiceTests.test_author_draft_is_rejected_after_one_off_choice tests.test_agent_author_tools.AgentExploreChoiceTests.test_author_draft_is_rejected_when_trust_downgrades_to_operator_safe tests.test_agent_author_tools.AgentExploreChoiceTests.test_author_install_is_rejected_under_operator_safe_before_dispatch tests.test_agent_goal_plan_review.AgentGoalPlanReviewTests.test_full_match_cannot_complete_without_persisted_explore_review -v`
  - Result: 19 tests run, 7 failures and 1 error.
  - Expected gaps: early bootstrap match incorrectly satisfied post-search ordering; `_coordinator_ready=True` forged readiness; ready direct start still required a private flag; same-ID older adapter blocked cleanup; one-off/operator-safe author calls dispatched; reuse completed without a review.
- `PYTHONPATH=. venv/bin/python scripts/agent-experience-chain-dry-run.py --write-report <temporary-report>`
  - Result: failed before report creation with `PermissionError: explore review requires authoritative onboarding readiness` at the direct solidify review start.
- With the final pre-copy trust recheck temporarily removed, `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_author_tools.AgentAuthorInstallApprovalTests.test_install_revalidates_trust_after_pending_approval -v`
  - Result: 1 test run, 1 failure because an operator-safe downgrade during pending approval still installed.

GREEN evidence:
- `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_onboarding_pipeline tests.test_agent_author_tools tests.test_agent_turn_lifecycle tests.test_agent_goal_plan_review tests.test_agent_api tests.test_agent_capability_graph tests.test_agent_browser_binding -v`
  - Result: 137 tests run, OK.
- `PYTHONPATH=. venv/bin/python scripts/agent-experience-chain-dry-run.py --write-report <temporary-report>`
  - Result: status `passed`; 3 of 3 fake-runtime scenarios passed.
- `node --test app/agent-worker/src/runtimeAdapter.test.mjs`
  - Result: 27 tests, 27 pass.
- `PYTHONPATH=. venv/bin/python -m py_compile core/agent/onboarding.py core/agent/service.py core/agent/soul_policy.py core/agent/capabilities/author.py scripts/agent-experience-chain-dry-run.py`
  - Result: exit 0.

Self-review:
- Author authorization is checked before a new tool call begins and again at the actual approved install side effect; completed idempotent replays remain replayable after the review reaches `installed`.
- The post-search confirmation is Gateway-generated and bound to a completed `scripts.search` call on the same turn. Worker bootstrap still receives its early match summary.
- Protected untracked docs were not modified or staged. No service, browser, Electron, live L2, push, merge, or PR was started/performed.

---

Task 4 fourth hardening and audit wave

Status: DONE

Findings addressed:
- Bound every author artifact ref to its private `turn_id` and `review_id`; later turns in the same session cannot validate or install an earlier turn's draft.
- Required persisted, ordered, same-ref `author.draft_adapter -> author.validate_adapter(valid=true) -> author.install_adapter` evidence before approval and rechecked it immediately before the copy side effect.
- Journaled artifact refs independently of tool output persistence, tolerated expired public refs during terminal cleanup, and preserved only the exact ref from a completed install call whose output confirms the same ref.
- Persisted `artifact_ref` in install output and stopped treating equal content hashes as install identity.
- Removed author artifact directories if capability-ref persistence fails.
- Froze trust-filtered review choices in private review metadata; operator-safe and restricted-prod reviews cannot offer `solidify`.
- Rejected Worker-forged explore-binding lifecycle events and required the ordered `browser.observe` evidence to be newer than and bound to the active acquisition.
- Made Python/JS DTOs and renderer state accept only backend-declared `one_off` / `solidify` choices, require `solidify_available === true`, preserve explicit empty choices plus `recommendation=reuse`, and render reuse as non-action copy.

RED evidence:
- Primary 10-test Python regression command:
  `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_author_tools.AgentAuthorToolServiceTests.test_draft_ref_persists_turn_and_review_provenance tests.test_agent_author_tools.AgentAuthorToolServiceTests.test_later_turn_in_same_session_cannot_validate_prior_turn_draft tests.test_agent_author_tools.AgentAuthorToolServiceTests.test_later_turn_in_same_session_cannot_install_prior_turn_draft tests.test_agent_author_tools.AgentAuthorInstallApprovalTests.test_install_requires_completed_validate_for_same_artifact tests.test_agent_author_tools.AgentAuthorInstallApprovalTests.test_install_rejects_validate_evidence_for_different_artifact tests.test_agent_author_tools.AgentAuthorInstallApprovalTests.test_install_rejects_out_of_order_draft_and_validate_evidence tests.test_agent_author_tools.AgentAuthorInstallApprovalTests.test_terminal_cleanup_preserves_only_exact_installed_artifact_ref tests.test_agent_onboarding_pipeline.AgentOnboardingCoordinatorTests.test_operator_safe_review_does_not_offer_solidify tests.test_agent_onboarding_pipeline.AgentOnboardingCoordinatorTests.test_restricted_prod_review_does_not_offer_solidify tests.test_agent_event_dto.AgentLifecycleEventDtoTests.test_explore_choices_keep_only_safe_backend_decisions_and_boolean_availability -v`
  - Result before implementation: 10 tests, 5 failures and 5 errors; all were expected gaps.
- Renderer/DTO command:
  `node --test app/src/renderer/components/AgentExploreReviewCard.test.js app/src/renderer/utils/agentWorkbenchState.test.js app/src/agentEventDto.test.js`
  - Result before implementation: 49 tests, 46 pass and 3 expected failures.
- Additional lifecycle audit command:
  `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_capability_graph.AgentCapabilityGraphTests.test_worker_cannot_forge_gateway_owned_lifecycle_events tests.test_agent_onboarding_pipeline.AgentOnboardingCoordinatorTests.test_reacquired_binding_requires_a_fresh_ordered_tool_chain tests.test_agent_onboarding_pipeline.AgentOnboardingCoordinatorTests.test_review_choices_are_frozen_when_match_changes_after_review_creation tests.test_agent_author_tools.AgentAuthorToolServiceTests.test_terminal_cleanup_uses_artifact_journal_when_draft_output_persistence_fails tests.test_agent_author_tools.AgentAuthorToolServiceTests.test_terminal_cleanup_removes_owned_artifact_after_public_ref_expiry -v`
  - Result before implementation: 5 tests produced 7 expected failures, including the binding-lifecycle subtests.
- Final stale-fixture RED:
  `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_goal_plan_review.AgentGoalPlanReviewTests.test_onboarding_with_gateway_evidence_can_complete_and_records_review -v`
  - Result: 1 error because its manually seeded `browser.observe` input did not identify the active binding. After adding the fixture's existing `browser_binding_id` and `run_uid`, the same command passed.

GREEN evidence:
- Broad Python bundle:
  `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_onboarding_pipeline tests.test_agent_author_tools tests.test_agent_turn_lifecycle tests.test_agent_goal_plan_review tests.test_agent_api tests.test_agent_capability_graph tests.test_agent_browser_binding tests.test_agent_event_dto -v`
  - Result: 154 tests, OK.
- Fake-runtime dry run:
  `PYTHONPATH=. venv/bin/python scripts/agent-experience-chain-dry-run.py --write-report /tmp/crawshrimp-task4-dry-run.json`
  - Result: status `passed`; 3 of 3 scenarios passed.
- Worker runtime:
  `node --test app/agent-worker/src/runtimeAdapter.test.mjs`
  - Result: 27 tests, 27 pass.
- Renderer/DTO:
  `node --test app/src/agentEventDto.test.js app/src/renderer/utils/agentWorkbenchState.test.js app/src/renderer/components/AgentExploreReviewCard.test.js`
  - Result: 49 tests, 49 pass.
- Python/JS syntax checks passed for every changed Python production/test file plus `app/src/agentEventDto.js` and `app/src/renderer/utils/agentWorkbenchState.js`.
- `cd app && npm run vite:build` completed successfully: 7070 modules transformed; only the existing large-chunk advisory was emitted.
- `git diff --check` passed.

Audit notes:
- Independent Critical/High review found no blocker.
- `AuthorCapabilities.install_adapter()` remains an unused low-level primitive that can install without independently querying the persisted chain. It has no non-test caller: all Worker/API author-tool execution routes through `AgentService.execute_tool()`, which checks the persisted ordered evidence before approval and again before `install_validated_adapter()`. This is a latent cleanup/API-footgun item, not a production bypass under the Gateway-owned authority boundary.
- The two protected untracked docs remain outside the commit. No service, browser, Electron, live L2, push, merge, or PR was started/performed.
