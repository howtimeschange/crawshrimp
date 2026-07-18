# Crawshrimp General Agent Remaining Platform Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (- [ ]) syntax for tracking.

**Goal:** Finish the remaining General Agent platform gaps after HEAD 833e3aa6: Gateway-owned capability matching, explicit Explore BrowserBinding ownership, deterministic onboarding, memory and UI replay, recoverable workspace autonomy, schedule/heartbeat, and goal-linked multi-capability execution.

**Architecture:** Keep Gateway plus SQLite authoritative. Build each remaining subsystem behind a narrow domain service, emit only allowlisted public events, and let Worker and Renderer consume those contracts without owning private runtime state. Execute in dependency order: CapabilityGraph and Explore Binding first, onboarding and memory next, Renderer after event contracts stabilize, then P1 autonomy, P3 scheduling, P4 composition, and finally an independently authorized L2.

**Tech Stack:** Python 3, FastAPI service layer, SQLite AgentStore and existing task_schedules/task_runs, Pydantic v2, unittest, Node ESM tests, Vue 3 renderer, existing BrowserRuntimeService and Agent Worker.

## Global Constraints

- Branch: codex/agent-browser-workspace.
- Worktree: /Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace.
- Frozen starting HEAD: 833e3aa614d6d4415938ae419aaa94fee551e51c.
- Preserve these pre-existing untracked files without overwriting or staging them:
  - docs/superpowers/plans/2026-07-17-crawshrimp-general-agent-authoritative-lifecycle.md
  - docs/superpowers/verification/2026-07-17-crawshrimp-general-agent-spec-gap-handoff.md
- Before every commit, verify HEAD, git status, reflog, and process ownership. Stop if another process owns or changes the worktree.
- Gateway/SQLite is the only authority for goals, capability matches, BrowserBinding ownership, tool status, approval, evidence, memory, review, schedule, heartbeat, and recovery.
- Worker never receives private target id, CDP/WebSocket address, runtime generation, local path, credential, cookie, provider payload, system prompt, or hidden reasoning.
- Renderer consumes public event DTOs and reconstructs state from event sequence; localStorage is only a cache.
- UI remains conversation-first. Do not add a permanent goal header, memory panel, trace panel, schedule dashboard, or second task center.
- Tool completion and failure always project from agent_tool_calls or Gateway events.
- one_off creates no adapter artifact. solidify requires both development zone and a developer_workspace or trusted_project trust mode.
- author.install_adapter remains copy-only, no-overwrite, human-approved, and hash-revalidated after approval.
- Memory rejects secret/path/runtime material rather than persisting redacted placeholders. Low-confidence memory is display-only and cannot enter the executable planning prompt.
- Workspace changes are preflighted and recoverable. Shell policy is enforced by the process launcher, not only described in metadata.
- Scheduling reuses task_schedules, task_instances, task_runs, APScheduler, Task Center, and data_sink heartbeat fields.
- Only stable, installed capability nodes may be scheduled. Profile hash or schema changes require a new confirmation.
- Do not push, merge, create a PR, or run live L2 under this plan.
- Live L2 requires a separate user authorization, safe page/account/allowlist, isolated ports, isolated data_root, isolated Electron user-data, and a temporary repository/worktree.

## Baseline

- Fresh backend baseline: 156 tests, zero failures.
- Fresh Worker/Renderer baseline: 92 tests, zero failures.
- Current catalog at plan time: 22 adapters and 71 tasks. Tests must calculate the live count instead of hard-coding the older 20/65 values from the design document.
- Event-backed Goal/Plan/Skill/PublicTrace/OpsReview is already accepted for P0; dedicated tables for those objects are not a prerequisite.

## File Map

Create:

- core/agent/capability_graph.py — build, persist, query, and score public capability nodes.
- core/agent/onboarding.py — derive deterministic onboarding state and review readiness from Gateway evidence.
- core/agent/hooks.py — validate and execute trust-scoped lifecycle hooks through the shell policy.
- core/agent/schedules.py — schedule goal parsing, preview, binding, hash validation, and mutation service.
- core/agent/heartbeat.py — heartbeat classification and persisted review generation.
- tests/test_agent_capability_graph.py
- tests/test_agent_onboarding_pipeline.py
- tests/test_agent_memory_policy.py
- tests/test_agent_workspace_rollback.py
- tests/test_agent_hooks_sandbox_recovery.py
- tests/test_agent_schedule_planner_heartbeat_review.py
- tests/test_agent_composition.py
- app/src/renderer/components/AgentInlineGoalCard.vue
- app/src/renderer/components/AgentInlinePlanCard.vue
- app/src/renderer/components/AgentInlineTraceCard.vue
- app/src/renderer/components/AgentInlineOpsReview.vue
- app/src/renderer/components/AgentInlineMemoryNote.vue
- app/src/renderer/components/AgentInlineScheduleCard.vue
- app/src/renderer/components/AgentInlineHeartbeatCard.vue
- component tests beside every new Renderer component.

Modify:

- core/agent/models.py
- core/agent/store.py
- core/agent/service.py
- core/agent/planner.py
- core/agent/goals.py
- core/agent/skills.py
- core/agent/soul_policy.py
- core/agent/review.py
- core/agent/public_trace.py
- core/agent/event_dto.py
- core/agent/tool_registry.py
- core/agent/tool_harness.py
- core/agent/capabilities/browser.py
- core/agent/capabilities/author.py
- core/agent/memory.py
- core/agent/workspace.py
- core/agent/workspace_tools.py
- core/agent/shell.py
- core/agent/shell_tools.py
- core/agent/schedule_tools.py
- core/browser_workspace/service.py only when the existing allocation/release primitive lacks an owner-safe operation.
- app/agent-worker/src/capabilityBroker.mjs
- app/agent-worker/src/runtimeAdapter.mjs
- app/agent-worker/src/orchestrationState.mjs
- app/src/agentEventDto.js
- app/src/renderer/utils/agentWorkbenchState.js
- app/src/renderer/utils/agentTurnPolling.js
- app/src/renderer/components/AgentThread.vue
- app/src/renderer/views/AgentWorkbench.vue

---

### Task 1: Persist a Stable Gateway Capability Catalog

**Files:**

- Create: core/agent/capability_graph.py
- Modify: core/agent/models.py
- Modify: core/agent/store.py
- Test: tests/test_agent_capability_graph.py

**Interfaces:**

- Produces CapabilityNode with capability_id, source, adapter_id, task_id, title, platform, domains, object_types, actions, input_schema, output_schema, browser_required, risk_profile, prerequisites, evidence_examples, profile_hash, reliability_score, and updated_at.
- Produces CapabilityGraph.refresh() -> list[dict].
- Produces CapabilityGraph.list_nodes(source="", limit=500) -> list[dict].
- Persists rows through AgentStore.replace_capability_catalog(nodes) and AgentStore.list_capabilities(...).
- Script ids remain script:{adapter_id}/{task_id}; platform tool ids remain tool:{canonical_tool}.

- [ ] **Step 1: Write the failing catalog contract**

    class AgentCapabilityGraphTests(unittest.TestCase):
        def test_refresh_covers_live_script_catalog_and_platform_tools(self):
            graph = CapabilityGraph(self.store)
            nodes = graph.refresh()
            script_nodes = [node for node in nodes if node["source"] == "adapter_task"]
            expected_tasks = sum(len(adapter.tasks or []) for adapter in adapter_loader.scan_all())
            self.assertEqual(len(script_nodes), expected_tasks)
            self.assertIn("tool:browser.observe", {node["capability_id"] for node in nodes})
            self.assertIn("tool:data.preview_table", {node["capability_id"] for node in nodes})
            self.assertIn("tool:workspace.apply_patch", {node["capability_id"] for node in nodes})
            self.assertTrue(all(node["profile_hash"] for node in nodes))

        def test_refresh_is_stable_and_replaces_removed_rows(self):
            first = self.graph.refresh()
            second = self.graph.refresh()
            self.assertEqual(
                [(row["capability_id"], row["profile_hash"]) for row in first],
                [(row["capability_id"], row["profile_hash"]) for row in second],
            )

- [ ] **Step 2: Run RED**

    PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_capability_graph -v

Expected: import failure for core.agent.capability_graph or missing AgentStore catalog methods.

- [ ] **Step 3: Implement the model, schema, and catalog builder**

The public construction boundary is:

    class CapabilityGraph:
        def __init__(self, store, adapters=None, tool_specs=None):
            self.store = store
            self.adapters = adapters
            self.tool_specs = tool_specs

        def refresh(self) -> list[dict]:
            nodes = self._build_script_nodes() + self._build_platform_tool_nodes()
            nodes.sort(key=lambda item: item["capability_id"])
            self.store.replace_capability_catalog(nodes)
            return self.store.list_capabilities(limit=max(1, len(nodes)))

        def list_nodes(self, source: str = "", limit: int = 500) -> list[dict]:
            return self.store.list_capabilities(source=source, limit=limit)

Hash the normalized public node excluding updated_at and reliability_score. Never persist script source, local paths, manifest paths, target ids, or secrets.

- [ ] **Step 4: Run GREEN and storage regression**

    PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_capability_graph tests.test_agent_store tests.test_agent_script_catalog -v

- [ ] **Step 5: Commit**

    git add core/agent/capability_graph.py core/agent/models.py core/agent/store.py tests/test_agent_capability_graph.py
    git diff --cached --check
    git commit -m "feat(agent): add gateway capability catalog"

---

### Task 2: Make Capability Matching and Public Trace Gateway-Owned

**Files:**

- Modify: core/agent/capability_graph.py
- Modify: core/agent/service.py
- Modify: core/agent/public_trace.py
- Modify: core/agent/event_dto.py
- Modify: app/src/agentEventDto.js
- Modify: app/agent-worker/src/capabilityBroker.mjs
- Test: tests/test_agent_capability_graph.py
- Test: tests/test_agent_event_dto.py
- Test: app/src/agentEventDto.test.js
- Test: app/agent-worker/src/capabilityBroker.test.mjs

**Interfaces:**

- Produces CapabilityGraph.match(goal, limit=8) -> dict with fit, confidence, matches, missing_capabilities, requires_approval, summary, and catalog_revision.
- Produces AgentService.ensure_capability_match(turn_id) -> persisted capability_match_summary event.
- Worker consumes Gateway match data when present and only uses its local scorer as compatibility fallback.

- [ ] **Step 1: Write failing authority and DTO tests**

    def test_match_is_persisted_as_public_gateway_summary(self):
        turn = self.service.create_turn(
            self.session["session_id"],
            "这个页面以后要能自动导出",
            "auto",
            self.session["model_ref"],
        )
        event = self.service.ensure_capability_match(turn["turn_id"])
        self.assertEqual(event["type"], "capability_match_summary")
        self.assertEqual(event["payload"]["kind"], "capability_match_summary")
        self.assertNotIn("target_id", json.dumps(event["payload"]))

The JavaScript DTO test must verify that unknown nested fields, target ids, paths, provider payloads, and credentials are removed while match labels, reasons, public capability ids, confidence, risk summary, and missing capabilities survive.

- [ ] **Step 2: Run RED**

    PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_capability_graph tests.test_agent_event_dto -v
    node --test app/src/agentEventDto.test.js app/agent-worker/src/capabilityBroker.test.mjs

- [ ] **Step 3: Implement deterministic scoring and event projection**

Scoring order is platform match, action match, object match, output match, then reliability. A platform mismatch cannot be overcome by keyword score. Return at most eight public matches. Persist with idempotency key capability-match:{turn_id}:{catalog_revision}.

The event payload shape is:

    {
        "trace_id": "trace:capability:{turn_id}",
        "session_id": session_id,
        "turn_id": turn_id,
        "goal_id": goal_id,
        "kind": "capability_match_summary",
        "title": "现有能力匹配",
        "summary": public_reason,
        "fit": fit,
        "confidence": confidence,
        "matches": public_matches,
        "missing_capabilities": missing,
        "items": trace_items,
    }

- [ ] **Step 4: Run GREEN**

    PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_capability_graph tests.test_agent_event_dto tests.test_agent_public_trace_projection tests.test_agent_api -v
    node --test app/src/agentEventDto.test.js app/agent-worker/src/capabilityBroker.test.mjs

- [ ] **Step 5: Commit**

    git add core/agent/capability_graph.py core/agent/service.py core/agent/public_trace.py core/agent/event_dto.py app/src/agentEventDto.js app/agent-worker/src/capabilityBroker.mjs tests/test_agent_capability_graph.py tests/test_agent_event_dto.py app/src/agentEventDto.test.js app/agent-worker/src/capabilityBroker.test.mjs
    git diff --cached --check
    git commit -m "feat(agent): own capability matching in gateway"

---

### Task 3: Allocate a Turn-Owned Explore BrowserBinding

**Files:**

- Modify: core/agent/service.py
- Modify: core/agent/capabilities/browser.py
- Modify: core/agent/tool_harness.py
- Modify: core/browser_workspace/service.py only if an owner-checked release helper is required.
- Test: tests/test_agent_browser_binding.py
- Test: tests/test_agent_onboarding_pipeline.py

**Interfaces:**

- Produces AgentService.acquire_explore_binding(turn_id, target_id, url="", title="") -> public binding DTO.
- Uses deterministic run_uid explore:{turn_id}, adapter_id agent-explore, task_id browser.observe, owner turn_id.
- Produces explore_binding_acquired and explore_binding_released public events.
- browser.observe accepts only run_uid or browser_binding_id. current_tab_id and focused_binding_id are removed from public schemas and dispatch.

- [ ] **Step 1: Write failing binding ownership tests**

    def test_turn_acquires_one_idempotent_explore_binding(self):
        first = self.service.acquire_explore_binding(
            self.turn["turn_id"], "target-selected", url="https://seller.example.test/page",
        )
        second = self.service.acquire_explore_binding(
            self.turn["turn_id"], "target-selected", url="https://seller.example.test/page",
        )
        self.assertEqual(first["browser_binding_id"], second["browser_binding_id"])
        self.assertEqual(first["run_uid"], f"explore:{self.turn['turn_id']}")

    def test_other_turn_cannot_reuse_explore_binding(self):
        binding = self.service.acquire_explore_binding(self.turn["turn_id"], "target-selected")
        with self.assertRaises(PermissionError):
            self.service.assert_explore_binding_owner(self.other_turn["turn_id"], binding["browser_binding_id"])

    def test_terminal_turn_releases_owned_explore_binding(self):
        binding = self.service.acquire_explore_binding(self.turn["turn_id"], "target-selected")
        asyncio.run(self.service.cancel_turn(self.turn["turn_id"]))
        self.assertRaises(
            BindingNotActive,
            self.browser_workspace.get_current,
            binding["browser_binding_id"],
        )

- [ ] **Step 2: Run RED**

    PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_browser_binding tests.test_agent_onboarding_pipeline -v

- [ ] **Step 3: Implement allocation, ownership assertion, and terminal release**

Inject BrowserRuntimeService into AgentService. Allocation may consume a private target id only at the Gateway/Main boundary. Public responses contain browser_binding_id, run_uid, state, url, and title only. Repeated acquisition returns the existing active binding for the same turn and rejects a different target.

Before any terminal transition, release only the binding whose owner equals the turn id and whose run_uid equals explore:{turn_id}. Never release another task's binding.

- [ ] **Step 4: Remove stale observe arguments and run GREEN**

    PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_browser_binding tests.test_browser_runtime_service tests.test_browser_session_binding tests.test_agent_tool_harness -v
    node --test tests/browser-workspace-ui.test.js app/src/agentEventDto.test.js

- [ ] **Step 5: Commit**

    git add core/agent/service.py core/agent/capabilities/browser.py core/agent/tool_harness.py core/browser_workspace/service.py tests/test_agent_browser_binding.py tests/test_agent_onboarding_pipeline.py
    git diff --cached --check
    git commit -m "feat(agent): bind explore runs to turns"

---

### Task 4: Enforce the Complete Onboarding State Machine

**Files:**

- Create: core/agent/onboarding.py
- Modify: core/agent/service.py
- Modify: core/agent/soul_policy.py
- Modify: core/agent/tool_registry.py
- Modify: core/agent/capabilities/author.py
- Test: tests/test_agent_onboarding_pipeline.py
- Test: tests/test_agent_author_tools.py
- Test: tests/test_agent_turn_lifecycle.py
- Test: app/agent-worker/src/runtimeAdapter.test.mjs

**Interfaces:**

- Produces OnboardingCoordinator.snapshot(turn_id) -> state derived only from persisted tool calls, explore review, capability match, approvals, and artifacts.
- Enforces ordered evidence: binding -> browser.observe -> knowledge.search -> scripts.search -> capability_match_summary -> explore review -> choice.
- Produces AuthorCapabilities.discard_artifact(session_id, artifact_ref) -> bool for uninstalled terminal artifacts.
- solidify is accepted only for development_zone and trust mode developer_workspace or trusted_project.

- [ ] **Step 1: Write failing one_off, solidify, and cleanup tests**

The FakeRuntimeBridge suite must prove:

    async def test_one_off_pipeline_does_not_create_adapter_artifact(self):
        await self.run_observe_knowledge_search_chain()
        review = self.service.get_explore_review(self.turn_id)
        result = self.service.choose_explore_review(
            self.turn_id, self.session_id, review["review_id"], "one_off",
        )
        self.assertEqual(result["state"], "one_off_completed")
        self.assertEqual(list((self.root / "agent-artifacts").rglob("manifest.yaml")), [])

    async def test_solidify_pipeline_stops_at_install_approval_pending(self):
        await self.run_observe_knowledge_search_chain()
        self.service.choose_explore_review(
            self.turn_id, self.session_id, self.review_id, "solidify",
        )
        draft = await self.call("author.draft_adapter", self.valid_files())
        await self.call("author.validate_adapter", {"artifact_ref": draft["artifact_ref"]})
        pending = asyncio.create_task(self.call(
            "author.install_adapter", {"artifact_ref": draft["artifact_ref"]},
        ))
        await self.wait_for_install_approval()
        self.assertFalse(pending.done())
        self.assertEqual(self.store.get_turn(self.turn_id)["status"], "awaiting_approval")

Add cancel, interrupt, recovery, restricted_prod, operator_safe, duplicate choice, invalid hash, and uninstalled artifact cleanup cases.

- [ ] **Step 2: Run RED**

    PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_onboarding_pipeline tests.test_agent_author_tools tests.test_agent_turn_lifecycle -v

- [ ] **Step 3: Implement coordinator and trust gates**

Do not allow explore review readiness after browser.observe alone. start_explore_review is called only when the three required tools are completed and the Gateway capability match is persisted. Fully satisfying matches produce a reuse recommendation; no-match and partial-match produce the one_off/solidify choice.

Terminal cleanup order is prepared intent, approval waiter, author artifact/ref, explore binding, worker token, attachment, then one OpsReview/evidence chain. Cleanup is idempotent and owner-scoped.

- [ ] **Step 4: Run GREEN**

    PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_onboarding_pipeline tests.test_agent_author_tools tests.test_agent_turn_lifecycle tests.test_agent_goal_plan_review tests.test_agent_api -v
    node --test app/agent-worker/src/runtimeAdapter.test.mjs

- [ ] **Step 5: Commit**

    git add core/agent/onboarding.py core/agent/service.py core/agent/soul_policy.py core/agent/tool_registry.py core/agent/capabilities/author.py tests/test_agent_onboarding_pipeline.py tests/test_agent_author_tools.py tests/test_agent_turn_lifecycle.py app/agent-worker/src/runtimeAdapter.test.mjs
    git diff --cached --check
    git commit -m "feat(agent): enforce onboarding lifecycle"

---

### Task 5: Close Memory Provenance and Soul-Policy Safety

**Files:**

- Modify: core/agent/memory.py
- Modify: core/agent/store.py
- Modify: core/agent/review.py
- Modify: core/agent/soul_policy.py
- Modify: core/agent/service.py
- Modify: core/agent/tool_harness.py
- Test: tests/test_agent_memory_policy.py
- Test: tests/test_agent_memory_persona.py

**Interfaces:**

- OpsMemoryService.remember requires scope from user/platform/adapter/task/page/field/workflow, memory_type from preference/field_knowledge/workflow/page_pattern/failure_pattern, source_goal_id, and source_review_id when created by a review.
- OpsMemoryService.search returns trusted_for_side_effects false below confidence 0.8.
- worker_bootstrap injects only trusted memories into the executable prompt and returns low-confidence memory_hints separately.
- OpsReview memory_writes contains persisted public memory ids created from low-risk findings.

- [ ] **Step 1: Write failing rejection, provenance, and confidence tests**

    def test_remember_rejects_secret_path_and_runtime_material(self):
        for content in (
            "authorization: Bearer abc",
            "/Users/alice/export.xlsx",
            "ws://127.0.0.1/devtools/page/target",
            "cookie=session",
        ):
            with self.subTest(content=content):
                with self.assertRaises(SensitiveMemoryRejected):
                    self.memory.remember(content)

    def test_low_confidence_memory_is_not_in_executable_prompt(self):
        self.memory.remember(
            "导出按钮可能在右上角", confidence=0.4, scope="page",
            kind="page_pattern",
        )
        bootstrap = self.bootstrap()
        self.assertNotIn("导出按钮可能在右上角", bootstrap["system_prompt"])
        self.assertIn("导出按钮可能在右上角", json.dumps(bootstrap["memory_hints"], ensure_ascii=False))

- [ ] **Step 2: Run RED**

    PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_memory_policy tests.test_agent_memory_persona -v

- [ ] **Step 3: Implement schema migration, rejection, split bootstrap, and review writes**

Do not convert forbidden values into stored redaction markers. Reject the write before AgentStore.create_memory. Automatic review writes are restricted to public page patterns, adapter aliases, workflow summaries, field meanings, and failure categories. Use idempotency key memory:{review_id}:{scope}:{key}.

- [ ] **Step 4: Run GREEN**

    PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_memory_policy tests.test_agent_memory_persona tests.test_agent_goal_plan_review tests.test_agent_api -v

- [ ] **Step 5: Commit**

    git add core/agent/memory.py core/agent/store.py core/agent/review.py core/agent/soul_policy.py core/agent/service.py core/agent/tool_harness.py tests/test_agent_memory_policy.py tests/test_agent_memory_persona.py
    git diff --cached --check
    git commit -m "feat(agent): close operational memory policy"

---

### Task 6: Rebuild Renderer State as a Replayable Conversation Timeline

**Files:**

- Create: app/src/renderer/components/AgentInlineGoalCard.vue
- Create: app/src/renderer/components/AgentInlinePlanCard.vue
- Create: app/src/renderer/components/AgentInlineTraceCard.vue
- Create: app/src/renderer/components/AgentInlineOpsReview.vue
- Create: app/src/renderer/components/AgentInlineMemoryNote.vue
- Create: tests beside the five components.
- Modify: app/src/renderer/utils/agentWorkbenchState.js
- Modify: app/src/renderer/utils/agentTurnPolling.js
- Modify: app/src/renderer/components/AgentThread.vue
- Modify: app/src/renderer/views/AgentWorkbench.vue
- Test: app/src/renderer/utils/agentWorkbenchState.test.js
- Test: app/src/renderer/components/AgentThread.source.test.js

**Interfaces:**

- Each session owns timeline: list of {id, sequence, kind, eventType, payload}.
- Timeline ids use event_id and preserve Gateway sequence ordering.
- Reducer projects lifecycle, messages, explore, approval, permission, shell, diff, memory, and later schedule events into the same ordered collection.
- Selecting a persisted terminal turn requests events from after=0 and reconstructs the projection.

- [ ] **Step 1: Write failing reducer replay tests**

    test('lifecycle events replay into one deterministic conversation timeline', () => {
      const events = lifecycleFixture()
      const once = reduceAgentEvents(emptyAgentWorkbenchState(), events)
      const twice = reduceAgentEvents(once, events)
      assert.deepEqual(twice.sessions['session-1'].timeline, once.sessions['session-1'].timeline)
      assert.deepEqual(
        once.sessions['session-1'].timeline.map(item => item.eventType),
        ['goal_identified', 'plan_created', 'reasoning_summary', 'toolchain_trace', 'ops_review'],
      )
    })

    test('serialize hydrate and gateway replay produce the same terminal timeline', () => {
      const reduced = reduceAgentEvents(fixtureState(), lifecycleFixture())
      const hydrated = hydrateWorkbenchSessions(serializeWorkbenchSessions(reduced))
      const replayed = reduceAgentEvents(clearTurnProjection(hydrated, 'turn-1'), lifecycleFixture())
      assert.deepEqual(replayed.sessions['session-1'].timeline, reduced.sessions['session-1'].timeline)
    })

- [ ] **Step 2: Run RED**

    node --test app/src/renderer/utils/agentWorkbenchState.test.js app/src/renderer/components/AgentThread.source.test.js

- [ ] **Step 3: Implement timeline projection and cards**

AgentThread iterates timeline once. It does not render all messages first and append all cards afterward. Cards show compact public summaries and expand locally without emitting turn-control events. Goal/Plan includes selected skill versions; Trace handles reasoning, capability match, toolchain, and evidence; OpsReview displays outcome, evidence/output counts, findings, next actions, and reusable candidates; Memory shows source and confidence.

- [ ] **Step 4: Add terminal replay and run GREEN**

    node --test app/src/renderer/utils/agentWorkbenchState.test.js app/src/renderer/utils/agentTurnPolling.test.js app/src/renderer/components/AgentInlineGoalCard.test.js app/src/renderer/components/AgentInlinePlanCard.test.js app/src/renderer/components/AgentInlineTraceCard.test.js app/src/renderer/components/AgentInlineOpsReview.test.js app/src/renderer/components/AgentInlineMemoryNote.test.js app/src/renderer/components/AgentThread.source.test.js tests/browser-workspace-ui.test.js

- [ ] **Step 5: Commit**

    git add app/src/renderer/components/AgentInlineGoalCard.vue app/src/renderer/components/AgentInlinePlanCard.vue app/src/renderer/components/AgentInlineTraceCard.vue app/src/renderer/components/AgentInlineOpsReview.vue app/src/renderer/components/AgentInlineMemoryNote.vue app/src/renderer/components/AgentInlineGoalCard.test.js app/src/renderer/components/AgentInlinePlanCard.test.js app/src/renderer/components/AgentInlineTraceCard.test.js app/src/renderer/components/AgentInlineOpsReview.test.js app/src/renderer/components/AgentInlineMemoryNote.test.js app/src/renderer/utils/agentWorkbenchState.js app/src/renderer/utils/agentWorkbenchState.test.js app/src/renderer/utils/agentTurnPolling.js app/src/renderer/utils/agentTurnPolling.test.js app/src/renderer/components/AgentThread.vue app/src/renderer/components/AgentThread.source.test.js app/src/renderer/views/AgentWorkbench.vue
    git diff --cached --check
    git commit -m "feat(agent): replay lifecycle in conversation"

---

### Task 7: Add Atomic Workspace Checkpoints and Rollback

**Files:**

- Modify: core/agent/store.py
- Modify: core/agent/workspace.py
- Modify: core/agent/workspace_tools.py
- Modify: core/agent/tool_registry.py
- Modify: core/agent/tool_harness.py
- Modify: core/agent/event_dto.py
- Modify: app/src/agentEventDto.js
- Modify: app/src/renderer/components/AgentDiffCard.vue
- Test: tests/test_agent_workspace_rollback.py
- Test: tests/test_agent_workspace_tools.py

**Interfaces:**

- WorkspaceService.apply_patch preflights every edit before the first write.
- Checkpoint stores private preimage blobs under data_root/agent-workspace-checkpoints/{session_id}/{checkpoint_id}; public events contain only relative names, hashes, line counts, and rollback availability.
- WorkspaceService.rollback(checkpoint_id, tool_call_id="") restores only files whose current hash matches the checkpoint new_hash.
- Adds workspace.rollback tool requiring permission.

- [ ] **Step 1: Write failing atomicity and rollback tests**

    def test_multi_file_patch_is_atomic_when_later_edit_is_invalid(self):
        before = self.read_all()
        with self.assertRaises(ValueError):
            self.workspace.apply_patch([
                {"path": "a.txt", "old": "A", "new": "A2"},
                {"path": "b.txt", "old": "missing", "new": "B2"},
            ])
        self.assertEqual(self.read_all(), before)

    def test_rollback_restores_preimage_and_refuses_diverged_file(self):
        changed = self.workspace.apply_patch([
            {"path": "a.txt", "old": "A", "new": "A2"},
        ])
        self.workspace.rollback(changed["checkpoint_id"])
        self.assertEqual((self.root / "a.txt").read_text(), "A")

- [ ] **Step 2: Run RED**

    PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_workspace_rollback tests.test_agent_workspace_tools -v

- [ ] **Step 3: Implement private snapshots, atomic preflight, and rollback**

Write snapshots before mutation using an atomic temporary directory and rename. Never expose snapshot paths. On rollback, verify ownership, writable root, denied paths, and new hash. A second rollback returns the first rollback event without rewriting files.

- [ ] **Step 4: Run GREEN**

    PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_workspace_rollback tests.test_agent_workspace_tools tests.test_agent_trust tests.test_agent_api -v
    node --test app/src/agentEventDto.test.js app/src/renderer/components/AgentDiffCard.test.js

- [ ] **Step 5: Commit**

    git add core/agent/store.py core/agent/workspace.py core/agent/workspace_tools.py core/agent/tool_registry.py core/agent/tool_harness.py core/agent/event_dto.py app/src/agentEventDto.js app/src/renderer/components/AgentDiffCard.vue tests/test_agent_workspace_rollback.py tests/test_agent_workspace_tools.py app/src/agentEventDto.test.js app/src/renderer/components/AgentDiffCard.test.js
    git diff --cached --check
    git commit -m "feat(agent): add recoverable workspace rollback"

---

### Task 8: Enforce Hooks, Shell Sandbox, and Restart Recovery

**Files:**

- Create: core/agent/hooks.py
- Modify: core/agent/shell.py
- Modify: core/agent/store.py
- Modify: core/agent/service.py
- Modify: core/agent/trust.py
- Test: tests/test_agent_hooks_sandbox_recovery.py
- Test: tests/test_agent_shell_tools.py

**Interfaces:**

- HookService supports pre_tool, post_tool, pre_install, and post_review hooks configured per trusted project.
- Hooks call command or HTTP only through trust policy, permission, timeout, output limit, and audit.
- Shell launcher applies a real macOS sandbox profile when sandbox-exec is available. network_policy deny launches with denied outbound networking. allowlist fails closed for network-capable commands unless allowed_hosts is nonempty and enforced by the selected launcher.
- AgentStore records process_id and process_generation for shell tasks.
- Service startup marks unrecoverable running shell tasks orphaned and emits shell_task plus review evidence; it never reports them completed.

- [ ] **Step 1: Write failing policy and recovery tests**

    async def test_network_deny_launcher_blocks_outbound_probe(self):
        result = await self.shell.exec(
            "python -c \"import socket; socket.create_connection(('example.com', 80), 1)\"",
            timeout_seconds=5,
        )
        self.assertNotEqual(result["status"], "completed")

    def test_startup_marks_old_running_shell_task_orphaned(self):
        task = self.store.create_shell_task(...)
        recovered = self.service.recover_shell_tasks()
        self.assertEqual(self.store.get_shell_task(task["shell_task_id"])["status"], "orphaned")
        self.assertEqual(len(recovered), 1)

Add tests proving operator_safe hooks are denied, trusted_project hooks are audited, pre_install can block installation, post_review cannot mutate Gateway state, and missing sandbox support fails closed for deny/allowlist network policy.

- [ ] **Step 2: Run RED**

    PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_hooks_sandbox_recovery tests.test_agent_shell_tools -v

- [ ] **Step 3: Implement the launcher, hook service, and recovery**

Do not shell-escape user content into a generated command. Command hooks are stored as argv lists and executed without a shell. HTTP hooks use the existing egress policy and reject redirects across origins. post_review runs after OpsReview persistence and cannot alter its outcome.

- [ ] **Step 4: Run GREEN**

    PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_hooks_sandbox_recovery tests.test_agent_shell_tools tests.test_agent_trust tests.test_agent_author_tools tests.test_agent_turn_lifecycle -v

- [ ] **Step 5: Commit**

    git add core/agent/hooks.py core/agent/shell.py core/agent/store.py core/agent/service.py core/agent/trust.py tests/test_agent_hooks_sandbox_recovery.py tests/test_agent_shell_tools.py
    git diff --cached --check
    git commit -m "feat(agent): enforce autonomous execution policy"

---

### Task 9: Add Schedule Goals, Preview, Approval, and Capability Binding

**Files:**

- Create: core/agent/schedules.py
- Modify: core/agent/goals.py
- Modify: core/agent/models.py
- Modify: core/agent/planner.py
- Modify: core/agent/skills.py
- Modify: core/agent/store.py
- Modify: core/agent/service.py
- Modify: core/agent/tool_registry.py
- Modify: core/agent/tool_harness.py
- Modify: core/agent/schedule_tools.py
- Test: tests/test_agent_schedule_planner_heartbeat_review.py

**Interfaces:**

- Adds schedule goal domain and fixed plan: match stable capability -> preview -> approval -> create or patch -> review.
- ScheduleService.preview(...) returns schedule_preview without mutating task_schedules or APScheduler.
- AgentStore persists agent_schedule_bindings with schedule_uid, goal_id, plan_id, capability_id, skill_id, capability_profile_hash, approval_id, and heartbeat policy.
- create/patch/enable/disable/run_now revalidate capability id, installed adapter/task schema, profile hash, risk, and login prerequisites.

- [ ] **Step 1: Write failing planner and fail-closed tests**

    def test_daily_export_language_builds_schedule_plan(self):
        goal = build_goal(self.turn("以后每天 9 点导出这个页面"))
        self.assertEqual(goal.domain, "schedule")
        plan = build_plan(goal, select_skills(goal.model_dump()))
        self.assertEqual(
            [step.step_id for step in plan.steps],
            ["match_stable_capability", "preview_schedule", "approve_schedule", "persist_schedule", "review_schedule"],
        )

    def test_preview_does_not_mutate_scheduler(self):
        preview = self.schedules.preview(...)
        self.assertTrue(preview["requires_confirmation"])
        self.assertEqual(data_sink.list_task_schedules(), [])

    def test_one_off_or_profile_hash_mismatch_cannot_be_scheduled(self):
        with self.assertRaises(ScheduleCapabilityRejected):
            self.schedules.create_from_approved_preview(self.one_off_preview)

- [ ] **Step 2: Run RED**

    PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_schedule_planner_heartbeat_review -v

- [ ] **Step 3: Implement schedule planner and binding service**

Use Asia/Shanghai product time. Store parameter summaries only in public events. Keep full validated params only in task_schedules. Repeated approval and create calls use the same preview id and schedule uid.

- [ ] **Step 4: Run GREEN**

    PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_schedule_planner_heartbeat_review tests.test_agent_schedule_tools tests.test_task_schedules_data_sink tests.test_task_schedules_api tests.test_task_schedules_scheduler tests.test_agent_api -v

- [ ] **Step 5: Commit**

    git add core/agent/schedules.py core/agent/goals.py core/agent/models.py core/agent/planner.py core/agent/skills.py core/agent/store.py core/agent/service.py core/agent/tool_registry.py core/agent/tool_harness.py core/agent/schedule_tools.py tests/test_agent_schedule_planner_heartbeat_review.py
    git diff --cached --check
    git commit -m "feat(agent): plan and bind stable schedules"

---

### Task 10: Persist Heartbeat Reviews and Render Schedule State

**Files:**

- Create: core/agent/heartbeat.py
- Modify: core/agent/store.py
- Modify: core/agent/service.py
- Modify: core/agent/schedule_tools.py
- Modify: core/agent/event_dto.py
- Modify: app/src/agentEventDto.js
- Create: app/src/renderer/components/AgentInlineScheduleCard.vue
- Create: app/src/renderer/components/AgentInlineHeartbeatCard.vue
- Modify: app/src/renderer/utils/agentWorkbenchState.js
- Modify: app/src/renderer/components/AgentThread.vue
- Test: tests/test_agent_schedule_planner_heartbeat_review.py
- Test: component and reducer tests.

**Interfaces:**

- HeartbeatService.review_run(...) classifies healthy, slow, stale, skipped, require_login, blocked, failed, completed, and orphaned.
- Stale only creates blocked/notify/review; it never changes the task engine result to completed.
- Active same-task conflict creates skipped review and no second browser allocation.
- Public schedule card supports preview/confirm, enable/disable, run-now, next run, and Task Center deep link through existing APIs.

- [ ] **Step 1: Write failing watchdog and Renderer tests**

Cover stale -> blocked review, active conflict -> skipped review, captcha/login -> require_login, restart -> orphaned review, completed -> output_ref/review linkage, and exact replay of schedule_summary plus heartbeat_summary.

- [ ] **Step 2: Run RED**

    PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_schedule_planner_heartbeat_review -v
    node --test app/src/renderer/components/AgentInlineScheduleCard.test.js app/src/renderer/components/AgentInlineHeartbeatCard.test.js app/src/renderer/utils/agentWorkbenchState.test.js

- [ ] **Step 3: Implement persisted reviews and cards**

Use agent_heartbeat_reviews for immutable review rows and agent_schedule_bindings for current policy. next_run_at is read from APScheduler and projected safely; it is not separately authoritative.

- [ ] **Step 4: Run GREEN**

    PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_schedule_planner_heartbeat_review tests.test_task_schedules_data_sink tests.test_task_schedules_scheduler -v
    node --test app/src/agentEventDto.test.js app/src/renderer/components/AgentInlineScheduleCard.test.js app/src/renderer/components/AgentInlineHeartbeatCard.test.js app/src/renderer/utils/agentWorkbenchState.test.js app/src/renderer/components/AgentThread.source.test.js

- [ ] **Step 5: Commit**

    git add core/agent/heartbeat.py core/agent/store.py core/agent/service.py core/agent/schedule_tools.py core/agent/event_dto.py app/src/agentEventDto.js app/src/renderer/components/AgentInlineScheduleCard.vue app/src/renderer/components/AgentInlineHeartbeatCard.vue app/src/renderer/components/AgentInlineScheduleCard.test.js app/src/renderer/components/AgentInlineHeartbeatCard.test.js app/src/renderer/utils/agentWorkbenchState.js app/src/renderer/utils/agentWorkbenchState.test.js app/src/renderer/components/AgentThread.vue tests/test_agent_schedule_planner_heartbeat_review.py
    git diff --cached --check
    git commit -m "feat(agent): review scheduled run health"

---

### Task 11: Persist Goal-Linked Multi-Capability Composition

**Files:**

- Modify: core/agent/models.py
- Modify: core/agent/planner.py
- Modify: core/agent/service.py
- Modify: core/agent/review.py
- Modify: app/agent-worker/src/orchestrationState.mjs
- Modify: app/agent-worker/src/runtimeAdapter.mjs
- Test: tests/test_agent_composition.py
- Test: app/agent-worker/src/runtimeAdapter.test.mjs
- Test: app/agent-worker/src/orchestrationState.test.mjs

**Interfaces:**

- OpsGoal adds optional parent_goal_id and continuation turns must name their parent explicitly.
- OpsPlan steps persist status transitions through plan_step_updated events.
- Composition supports scripts.run -> result_files -> data.preview_table or data.summarize_output -> evidence-backed report.
- blocked continuation resumes from persisted plan/tool/output state and never repeats completed side effects.

- [ ] **Step 1: Write failing composition and resume tests**

    async def test_export_then_analysis_is_one_goal_with_evidence(self):
        result = await self.run_composition_goal()
        self.assertEqual(result["steps"], ["scripts.run", "data.preview_table", "report"])
        review = self.store.get_latest_event(self.turn_id, "ops_review")
        self.assertTrue(review["payload"]["output_refs"])
        self.assertTrue(review["payload"]["evidence_refs"])

    async def test_blocked_resume_does_not_repeat_completed_script(self):
        first = await self.run_until_blocked()
        resumed = await self.resume(first["goal_id"])
        self.assertEqual(self.tool_call_count("scripts.run"), 1)
        self.assertEqual(resumed["status"], "completed")

- [ ] **Step 2: Run RED**

    PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_composition -v
    node --test app/agent-worker/src/orchestrationState.test.mjs app/agent-worker/src/runtimeAdapter.test.mjs

- [ ] **Step 3: Implement plan transitions, explicit lineage, and evidence analysis**

Do not infer parent goals by textual similarity. The client or worker passes parent_goal_id from a persisted blocked review. Result analysis accepts only same-session output_ref values and preserves the existing raw-path rejection.

- [ ] **Step 4: Run GREEN**

    PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_composition tests.test_agent_goal_plan_review tests.test_agent_public_trace_projection tests.test_agent_api -v
    node --test app/agent-worker/src/orchestrationState.test.mjs app/agent-worker/src/runtimeAdapter.test.mjs

- [ ] **Step 5: Commit**

    git add core/agent/models.py core/agent/planner.py core/agent/service.py core/agent/review.py app/agent-worker/src/orchestrationState.mjs app/agent-worker/src/runtimeAdapter.mjs tests/test_agent_composition.py app/agent-worker/src/orchestrationState.test.mjs app/agent-worker/src/runtimeAdapter.test.mjs
    git diff --cached --check
    git commit -m "feat(agent): compose goal linked capabilities"

---

### Task 12: Full Verification, Documentation, and L2 Authorization Gate

**Files:**

- Create: docs/superpowers/verification/2026-07-17-crawshrimp-general-agent-remaining-platform.md
- Modify: this plan only to check completed boxes and record deviations that were implemented.

**Interfaces:**

- Verification report records exact HEAD, commands, counts, limitations, and the independent L2 gate.
- It does not claim live browser, schedule, shell sandbox, or real account validation unless those commands were run in the isolated authorized environment.

**Task 12 verification note:** Live preflight at `43f2f9228d93005d1264b8942f3a487a5e29504b` found the previously missing Task 12 test and syntax paths present. Verification intentionally did not persist gate logs inside the repo; exact commands, counts, warnings, remediations, and remaining blockers are recorded in `docs/superpowers/verification/2026-07-17-crawshrimp-general-agent-remaining-platform.md`. The focused remediation gates, broad Python baseline, broad Node baseline, and full app Node suite now pass. Full Python discovery remains blocked because `pytest` is not installed and is not declared in the dependency metadata found in this worktree.

- [x] **Step 1: Run focused new suites**

    PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_capability_graph tests.test_agent_onboarding_pipeline tests.test_agent_memory_policy tests.test_agent_workspace_rollback tests.test_agent_hooks_sandbox_recovery tests.test_agent_schedule_planner_heartbeat_review tests.test_agent_composition -v

    node --test app/agent-worker/src/capabilityBroker.test.mjs app/agent-worker/src/orchestrationState.test.mjs app/agent-worker/src/runtimeAdapter.test.mjs app/src/agentEventDto.test.js app/src/renderer/utils/agentWorkbenchState.test.js app/src/renderer/utils/agentTurnPolling.test.js app/src/renderer/components/AgentInlineGoalCard.test.js app/src/renderer/components/AgentInlinePlanCard.test.js app/src/renderer/components/AgentInlineTraceCard.test.js app/src/renderer/components/AgentInlineOpsReview.test.js app/src/renderer/components/AgentInlineMemoryNote.test.js app/src/renderer/components/AgentInlineScheduleCard.test.js app/src/renderer/components/AgentInlineHeartbeatCard.test.js

- [x] **Step 2: Run broad backend and Renderer regressions**

Use at least the 156-test Python baseline and 92-test Node baseline recorded in this plan, plus all newly added suites. Broaden to the repository full suites when shared store, DTO, scheduler, or runtime changes affect tests outside that baseline.

- [x] **Step 3: Run syntax, diff, and plan self-review**

    PYTHONPATH=. venv/bin/python -m py_compile core/agent/capability_graph.py core/agent/onboarding.py core/agent/memory.py core/agent/soul_policy.py core/agent/review.py core/agent/workspace.py core/agent/shell.py core/agent/hooks.py core/agent/schedules.py core/agent/heartbeat.py core/agent/store.py core/agent/service.py core/agent/event_dto.py core/api_server.py
    node --check app/agent-worker/src/capabilityBroker.mjs
    node --check app/agent-worker/src/orchestrationState.mjs
    node --check app/agent-worker/src/runtimeAdapter.mjs
    node --check app/src/agentEventDto.js
    git diff --check
    rg -n 'T[B]D|T[O]DO|implement lat[e]r|fill in deta[i]ls|Similar to Tas[k]' docs/superpowers/plans/2026-07-17-crawshrimp-general-agent-remaining-platform.md

The final rg command must return no matches.

- [x] **Step 4: Write and commit verification report**

    git add docs/superpowers/plans/2026-07-17-crawshrimp-general-agent-remaining-platform.md docs/superpowers/verification/2026-07-17-crawshrimp-general-agent-remaining-platform.md
    git diff --cached --check
    git commit -m "test(agent): verify remaining platform closure"

- [x] **Step 5: Stop at the independent L2 gate**

Request explicit authorization before starting any real browser, Electron, schedule, shell/workspace, or account-backed L2. The request must name the page/account, allowed side effects, isolated ports, data_root, Electron user-data, temporary repo/worktree, cleanup target, and expected evidence.

## Plan Self-Review Checklist

- [x] Every spec layer from CapabilityGraph through P4 maps to a task.
- [x] P0 onboarding and Renderer gates precede P1/P3/P4 work.
- [x] Current live adapter/task count is computed dynamically.
- [x] Public DTOs never include runtime-private fields.
- [x] All state-changing tasks use RED -> GREEN -> regression -> commit.
- [x] Existing scheduler and Task Center remain authoritative.
- [x] Dedicated goal/plan/review/trace tables remain deferred until event contracts stabilize.
- [x] L2 is explicitly excluded without separate authorization.
