# Crawshrimp General Agent Authoritative Lifecycle Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the first verified product-loop gap by making Goal, Plan, Skill selection, Public Trace, Soul-policy evidence checks, and OpsReview durable Gateway-owned events for every P0 onboarding goal.

**Architecture:** Keep SQLite `agent_events` and `agent_tool_calls` as the P0 authority, as explicitly allowed by the platform spec, and defer dedicated `agent_goals` / `agent_plans` / `agent_ops_reviews` tables until the event contracts are proven. `AgentService` owns lifecycle integration; planner and review modules are deterministic domain services; Public Trace reads tool status back from `AgentStore` instead of accepting model-reported completion. This batch exposes safe events but does not yet implement BrowserBinding acquisition, CapabilityGraph, the complete onboarding pipeline, or renderer cards.

**Tech Stack:** Python 3, FastAPI service layer, SQLite `AgentStore`, Pydantic v2, `unittest`, Node ESM DTO tests, existing Gateway worker/tool lifecycle.

## Global Constraints

- Branch: `codex/agent-browser-workspace`.
- Worktree: `/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace`.
- Frozen starting HEAD: `a0884de316c0f79431603810fd200523cf06fa79`.
- Preserve the untracked handoff file `docs/superpowers/verification/2026-07-17-crawshrimp-general-agent-spec-gap-handoff.md`; do not clean, overwrite, stage, or delete it unless the user explicitly requests that action.
- Before the first write and before every commit, re-run `git status --short --branch`, `git rev-parse HEAD`, `git reflog -5`, and the worktree process check. Stop if another session moves HEAD or owns the worktree.
- Do not start the existing backend, frontend, Electron shell, managed Chrome, or scheduler. This batch is unit/contract only.
- Gateway/SQLite remains the only authority for goal, plan, tool status, permission, evidence, and review state. Worker and renderer receive public DTOs only.
- P0 uses one goal per initiating turn. Approval, explore choice, tool calls, and finish actions remain on that turn. Multi-turn goal continuation requires an explicit future `parent_goal_id` contract and is not inferred heuristically here.
- P0 may persist goal/plan/review/trace through `agent_events`; dedicated tables are a later migration after the event schema is stable.
- Toolchain `completed` / `failed` status must come from `agent_tool_calls` or Gateway events. Model text and worker payloads cannot declare a tool complete.
- An onboarding goal cannot finish as `completed` without persisted observe, knowledge search, capability search, and explore-review evidence.
- Public payloads must not expose absolute paths, CDP/WebSocket identifiers, target/runtime generations, credentials, tokens, cookies, system prompts, provider payloads, or hidden reasoning.
- UI remains conversation-first. This batch adds no dashboard, side panel, or renderer layout.
- `one_off` must not create adapter artifacts. `solidify` remains development-zone-only and will receive a stronger trust-mode gate in the next onboarding batch.
- Cancel, interrupt, restart recovery, and repeated finish calls must be idempotent and must leave exactly one OpsReview event.
- Do not push, merge, create a PR, or run live L2 in this plan.

## Scope Check

This plan is the first of four independently testable batches:

1. **This plan:** Gateway-owned Goal/Plan/Skill/PublicTrace/OpsReview lifecycle and safe public event contracts.
2. **Next plan:** CapabilityGraph plus an explicit onboarding BrowserBinding path. The recommended binding design is a Gateway-created explore `run_uid` for the current turn, with the human-selected tab used only before allocation; all observe calls then use `browser_binding_id` or `run_uid`, never UI focus.
3. **Following plan:** Full FakeRuntimeBridge onboarding for `observe -> knowledge.search -> scripts.search -> capability match -> explore review -> one_off/solidify`, including restricted trust-mode gates and terminal cleanup.
4. **Following plan:** Conversation-first renderer replay/cards, then memory feedback, P1 rollback/hooks/sandbox, P3 schedule/heartbeat, P4 composition, and separately authorized L2.

The platform spec permits P0 event-backed models, so this plan deliberately does not add all proposed dedicated tables. It also does not claim the existing P0 contract covers onboarding; that contract currently proves trust/workspace/shell behavior only.

## File Map

Create:

- `core/agent/planner.py` — deterministic `OpsGoal` and fixed P0 onboarding `OpsPlan` builders.
- `core/agent/review.py` — evidence aggregation and idempotent `OpsReview` payload builder.
- `core/agent/soul_policy.py` — auditable evidence-first completion checks; no prompt-only enforcement.
- `tests/test_agent_goal_plan_review.py` — goal/plan/bootstrap/finish/recovery lifecycle tests.
- `tests/test_agent_public_trace_projection.py` — authoritative tool-call projection and redaction tests.
- `tests/test_agent_event_dto.py` — Python lifecycle-event allowlist and nested-redaction tests.
- `docs/superpowers/verification/2026-07-17-crawshrimp-general-agent-authoritative-lifecycle.md` — commands, results, limitations, and next gate.

Modify:

- `core/agent/models.py` — stable P0 public/domain models.
- `core/agent/goals.py` — keep classification, delegate normalized object construction to the planner.
- `core/agent/skills.py` — expose stable `skill_id`, name, version, and procedure data used by persisted events.
- `core/agent/public_trace.py` — remove caller-owned terminal status and add store-backed projection.
- `core/agent/store.py` — idempotent event append, event lookup, and per-turn tool-call listing.
- `core/agent/service.py` — ensure context on create/bootstrap; project traces around tool execution; create review on all terminal paths.
- `core/agent/event_dto.py` — dedicated public allowlists for the seven new lifecycle event types.
- `app/src/agentEventDto.js` — exact JS parity with the Python event DTO.
- `tests/test_agent_store.py` — idempotent event helper/query coverage.
- `tests/test_agent_api.py` — worker bootstrap and terminal lifecycle contract coverage.
- `tests/test_agent_turn_lifecycle.py` — cancel/interrupt/recovery review coverage.
- `app/src/agentEventDto.test.js` — public event allowlist/redaction parity.

---

### Task 1: Freeze the Event-Backed Domain Contract

**Files:**

- Modify: `core/agent/models.py`
- Modify: `core/agent/store.py`
- Modify: `tests/test_agent_store.py`
- Test: `tests/test_agent_store.py`

**Interfaces:**

- Produces: `OpsGoal`, `OpsPlanStep`, `OpsPlan`, `OpsReview`, `AgentPublicTraceItem`, and `AgentPublicTrace` Pydantic models.
- Produces: `AgentStore.append_event_once(turn_id, event_type, payload, idempotency_key) -> dict`.
- Produces: `AgentStore.get_latest_event(turn_id, event_type) -> dict | None`.
- Produces: `AgentStore.list_tool_calls_for_turn(turn_id) -> list[dict]` ordered by sequence.
- Consumes: existing `agent_events.idempotency_key` and `agent_tool_calls` rows.
- Storage rule: event ids are append-only; lifecycle idempotency keys are stable per turn and state.

- [ ] **Step 1: Write the failing store contract tests**

Add these tests to `tests/test_agent_store.py` using the file's existing temporary-store fixture:

```python
def test_append_event_once_replays_the_same_lifecycle_event(self):
    store = AgentStore(self.db_path)
    self.addCleanup(store.close)
    session = store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
    turn = store.create_turn(session["session_id"], "这个页面以后要能自动导出", "auto", session["model_ref"])

    first = store.append_event_once(
        turn["turn_id"],
        "goal_identified",
        {"goal_id": f"goal:{turn['turn_id']}", "domain": "onboarding"},
        f"goal:{turn['turn_id']}",
    )
    second = store.append_event_once(
        turn["turn_id"],
        "goal_identified",
        {"goal_id": f"goal:{turn['turn_id']}", "domain": "onboarding"},
        f"goal:{turn['turn_id']}",
    )

    self.assertEqual(first["event_id"], second["event_id"])
    matching = [event for event in store.list_events(turn["turn_id"]) if event["type"] == "goal_identified"]
    self.assertEqual(len(matching), 1)
    self.assertEqual(store.get_latest_event(turn["turn_id"], "goal_identified")["event_id"], first["event_id"])


def test_list_tool_calls_for_turn_is_sequence_ordered(self):
    store = AgentStore(self.db_path)
    self.addCleanup(store.close)
    session = store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
    turn = store.create_turn(session["session_id"], "inspect", "auto", session["model_ref"])
    store.begin_tool_call(turn["turn_id"], "call-b", "knowledge.search", {"query": "B"}, "idem-b")
    store.begin_tool_call(turn["turn_id"], "call-a", "browser.observe", {"run_uid": "run-a"}, "idem-a")

    rows = store.list_tool_calls_for_turn(turn["turn_id"])

    self.assertEqual([row["tool_call_id"] for row in rows], ["call-b", "call-a"])
    self.assertEqual([row["sequence"] for row in rows], [1, 2])
```

- [ ] **Step 2: Run the tests and verify RED**

Run:

```bash
PYTHONPATH=. venv/bin/python -m unittest \
  tests.test_agent_store.AgentStoreTests.test_append_event_once_replays_the_same_lifecycle_event \
  tests.test_agent_store.AgentStoreTests.test_list_tool_calls_for_turn_is_sequence_ordered -v
```

Expected: both tests fail because the three store helpers do not exist.

- [ ] **Step 3: Add the P0 domain models**

Extend the import in `core/agent/models.py` to `from typing import Any, Literal`, then add these exact models below `PermissionRequest`:

```python
class OpsGoal(BaseModel):
    goal_id: str
    session_id: str
    turn_id: str
    user_text: str
    domain: Literal["onboarding", "workspace", "general"]
    target_platforms: list[str] = Field(default_factory=list)
    target_objects: list[str] = Field(default_factory=list)
    desired_outcome: str
    success_criteria: list[str] = Field(default_factory=list)


class OpsPlanStep(BaseModel):
    step_id: str
    label: str
    canonical_tool: str = ""
    status: Literal["planned", "running", "completed", "blocked", "failed", "skipped", "awaiting_approval"] = "planned"
    evidence_requirements: list[str] = Field(default_factory=list)


class OpsPlan(BaseModel):
    plan_id: str
    goal_id: str
    status: Literal["draft", "awaiting_input", "awaiting_approval", "running", "completed", "blocked", "failed"] = "draft"
    steps: list[OpsPlanStep] = Field(default_factory=list)
    required_inputs: list[str] = Field(default_factory=list)
    approval_points: list[str] = Field(default_factory=list)
    expected_outputs: list[str] = Field(default_factory=list)
    fallback_paths: list[str] = Field(default_factory=list)


class AgentPublicTraceItem(BaseModel):
    item_id: str
    label: str
    purpose: str
    source: Literal["planner", "skill", "capability_graph", "gateway_event", "tool_call", "review"]
    status: Literal["planned", "running", "completed", "blocked", "failed", "skipped", "awaiting_approval"]
    canonical_tool: str = ""
    safe_args_summary: dict[str, Any] = Field(default_factory=dict)
    evidence_refs: list[str] = Field(default_factory=list)
    output_refs: list[str] = Field(default_factory=list)
    review_refs: list[str] = Field(default_factory=list)
    approval_id: str = ""
    risk_summary: str = ""


class AgentPublicTrace(BaseModel):
    trace_id: str
    session_id: str
    turn_id: str
    goal_id: str
    kind: Literal["reasoning_summary", "toolchain_trace", "capability_match_summary", "evidence_chain"]
    title: str
    summary: str
    items: list[AgentPublicTraceItem] = Field(default_factory=list)


class OpsReview(BaseModel):
    review_id: str
    goal_id: str
    plan_id: str
    outcome: Literal["completed", "blocked", "failed", "cancelled", "interrupted", "one_off_completed", "solidified"]
    evidence_refs: list[str] = Field(default_factory=list)
    output_refs: list[str] = Field(default_factory=list)
    findings: list[str] = Field(default_factory=list)
    decisions: list[str] = Field(default_factory=list)
    persona_notes: list[str] = Field(default_factory=list)
    skill_trace: list[dict[str, str]] = Field(default_factory=list)
    memory_writes: list[dict[str, Any]] = Field(default_factory=list)
    next_actions: list[str] = Field(default_factory=list)
    reusable_workflow_candidates: list[str] = Field(default_factory=list)
```

- [ ] **Step 4: Implement idempotent event/query helpers**

Add these methods to `AgentStore` in `core/agent/store.py`. Reuse `_event_from_row()` and `_tool_call_from_row()` already present in the file:

```python
def append_event_once(self, turn_id: str, event_type: str, payload: dict, idempotency_key: str) -> dict:
    key = str(idempotency_key or "").strip()
    if not key:
        raise ValueError("event idempotency_key is required")
    with self._connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            "SELECT * FROM agent_events WHERE idempotency_key=?",
            (key,),
        ).fetchone()
        if existing is not None:
            if existing["turn_id"] != turn_id or existing["event_type"] != event_type:
                raise AgentIdempotencyConflict("event idempotency key belongs to another lifecycle event")
            return self._event_from_row(existing)
        turn_exists = conn.execute("SELECT 1 FROM agent_turns WHERE turn_id=?", (turn_id,)).fetchone()
        if turn_exists is None:
            raise KeyError(turn_id)
        sequence = conn.execute(
            "SELECT COALESCE(MAX(sequence), 0) + 1 FROM agent_events WHERE turn_id=?",
            (turn_id,),
        ).fetchone()[0]
        event_id = f"event-{uuid4().hex}"
        created_at = _now_iso()
        conn.execute(
            """
            INSERT INTO agent_events(event_id, turn_id, sequence, event_type, payload_json, idempotency_key, created_at)
            VALUES(?,?,?,?,?,?,?)
            """,
            (event_id, turn_id, sequence, event_type, json.dumps(payload or {}, ensure_ascii=False), key, created_at),
        )
        row = conn.execute("SELECT * FROM agent_events WHERE event_id=?", (event_id,)).fetchone()
    return self._event_from_row(row)


def get_latest_event(self, turn_id: str, event_type: str) -> dict | None:
    with self._connect() as conn:
        row = conn.execute(
            """
            SELECT * FROM agent_events
            WHERE turn_id=? AND event_type=?
            ORDER BY sequence DESC
            LIMIT 1
            """,
            (turn_id, event_type),
        ).fetchone()
    return self._event_from_row(row) if row is not None else None


def list_tool_calls_for_turn(self, turn_id: str) -> list[dict]:
    with self._connect() as conn:
        if conn.execute("SELECT 1 FROM agent_turns WHERE turn_id=?", (turn_id,)).fetchone() is None:
            raise KeyError(turn_id)
        rows = conn.execute(
            "SELECT * FROM agent_tool_calls WHERE turn_id=? ORDER BY sequence ASC",
            (turn_id,),
        ).fetchall()
    return [self._tool_call_from_row(row) for row in rows]
```

- [ ] **Step 5: Run GREEN and the store regression**

Run:

```bash
PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_store -v
```

Expected: all store tests pass; no database file appears in the repository.

- [ ] **Step 6: Commit Task 1**

```bash
git add core/agent/models.py core/agent/store.py tests/test_agent_store.py
git diff --cached --check
git commit -m "feat(agent): define authoritative lifecycle events"
```

---

### Task 2: Persist Goal, Plan, and Skill Selection on Turn Creation

**Files:**

- Create: `core/agent/planner.py`
- Create: `tests/test_agent_goal_plan_review.py`
- Modify: `core/agent/goals.py`
- Modify: `core/agent/skills.py`
- Modify: `core/agent/public_trace.py`
- Modify: `core/agent/service.py`
- Modify: `tests/test_agent_api.py`

**Interfaces:**

- Produces: `build_goal(turn: dict) -> OpsGoal` with deterministic id `goal:{turn_id}`.
- Produces: `build_plan(goal: OpsGoal, skills: list[dict]) -> OpsPlan` with deterministic id `plan:{turn_id}`.
- Produces: `AgentService._ensure_turn_product_context(turn_id) -> dict` returning `goal`, `plan`, `skills`, and `reasoning_summary`.
- `create_turn()` persists the context before returning.
- `worker_bootstrap()` reuses/backfills the context and returns it without private state.

- [ ] **Step 1: Write the failing lifecycle test**

Create `tests/test_agent_goal_plan_review.py` with this setup and first test:

```python
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.agent.models import ModelRef
from core.agent.service import AgentService
from core.agent.store import AgentStore


class AgentGoalPlanReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.root = Path(self.tmpdir.name)
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.service = AgentService(self.store, data_root=self.root, development_zone=True)
        self.addCleanup(self.service.close)
        self.session = self.service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))

    def test_create_turn_persists_one_goal_plan_skill_set_and_bootstrap_reuses_it(self):
        turn = self.service.create_turn(
            self.session["session_id"],
            "这个页面以后要能自动导出",
            "auto",
            self.session["model_ref"],
        )
        events = self.store.list_events(turn["turn_id"])
        lifecycle = [event for event in events if event["type"] in {
            "goal_identified", "plan_created", "skill_selected", "reasoning_summary",
        }]

        self.assertEqual([event["type"] for event in lifecycle[:2]], ["goal_identified", "plan_created"])
        self.assertEqual(sum(event["type"] == "goal_identified" for event in lifecycle), 1)
        self.assertEqual(sum(event["type"] == "plan_created" for event in lifecycle), 1)
        self.assertEqual(
            [event["payload"]["name"] for event in lifecycle if event["type"] == "skill_selected"],
            ["general-agent-skill", "web-onboarding-skill", "crawshrimp-adapter-skill", "web-automation-skill"],
        )
        goal = next(event["payload"] for event in lifecycle if event["type"] == "goal_identified")
        plan = next(event["payload"] for event in lifecycle if event["type"] == "plan_created")
        self.assertEqual(goal["goal_id"], f"goal:{turn['turn_id']}")
        self.assertEqual(plan["goal_id"], goal["goal_id"])
        self.assertEqual(
            [step["canonical_tool"] for step in plan["steps"][:3]],
            ["browser.observe", "knowledge.search", "scripts.search"],
        )

        context = self.service._ensure_turn_product_context(turn["turn_id"])
        replayed = self.store.list_events(turn["turn_id"])
        self.assertEqual(context["goal"]["goal_id"], goal["goal_id"])
        self.assertEqual(sum(event["type"] == "goal_identified" for event in replayed), 1)
        self.assertEqual(sum(event["type"] == "plan_created" for event in replayed), 1)
```

- [ ] **Step 2: Run the test and verify RED**

Run:

```bash
PYTHONPATH=. venv/bin/python -m unittest \
  tests.test_agent_goal_plan_review.AgentGoalPlanReviewTests.test_create_turn_persists_one_goal_plan_skill_set_and_bootstrap_reuses_it -v
```

Expected: fail because `planner.py` and `_ensure_turn_product_context()` do not exist.

- [ ] **Step 3: Implement deterministic P0 planning**

Create `core/agent/planner.py` with this complete implementation:

```python
from __future__ import annotations

from core.agent.goals import classify_goal
from core.agent.models import OpsGoal, OpsPlan, OpsPlanStep


ONBOARDING_STEPS = [
    OpsPlanStep(step_id="observe", label="观察当前页面", canonical_tool="browser.observe", evidence_requirements=["page_observation"]),
    OpsPlanStep(step_id="knowledge", label="搜索历史知识", canonical_tool="knowledge.search", evidence_requirements=["knowledge_search_result"]),
    OpsPlanStep(step_id="capability", label="搜索现有能力", canonical_tool="scripts.search", evidence_requirements=["capability_search_result"]),
    OpsPlanStep(step_id="review", label="形成探查复核", evidence_requirements=["explore_review"]),
    OpsPlanStep(step_id="choice", label="等待一次性处理或固化选择", status="awaiting_approval", evidence_requirements=["one_off_or_solidify_choice"]),
    OpsPlanStep(step_id="author", label="在批准后固化能力", canonical_tool="author.draft_adapter", evidence_requirements=["validated_artifact", "install_approval"]),
]


def build_goal(turn: dict) -> OpsGoal:
    classified = classify_goal(str(turn.get("content") or ""))
    return OpsGoal(
        goal_id=f"goal:{turn['turn_id']}",
        session_id=str(turn["session_id"]),
        turn_id=str(turn["turn_id"]),
        user_text=str(classified.get("user_text") or turn.get("content") or ""),
        domain=str(classified.get("domain") or "general"),
        target_platforms=list(classified.get("target_platforms") or []),
        target_objects=list(classified.get("target_objects") or []),
        desired_outcome=str(classified.get("desired_outcome") or "answer_or_plan"),
        success_criteria=list(classified.get("success_criteria") or []),
    )


def build_plan(goal: OpsGoal, skills: list[dict]) -> OpsPlan:
    if goal.domain == "onboarding":
        return OpsPlan(
            plan_id=f"plan:{goal.turn_id}",
            goal_id=goal.goal_id,
            status="running",
            steps=[step.model_copy(deep=True) for step in ONBOARDING_STEPS],
            required_inputs=["explicit_browser_binding"],
            approval_points=["explore_choice", "author.install_adapter"],
            expected_outputs=["explore_review", "one_off_result_or_validated_adapter"],
            fallback_paths=["reuse_existing_capability", "one_off", "blocked_with_evidence"],
        )
    return OpsPlan(
        plan_id=f"plan:{goal.turn_id}",
        goal_id=goal.goal_id,
        status="running",
        steps=[OpsPlanStep(step_id="respond", label="基于可核验证据回答或规划", evidence_requirements=["public_response"] )],
        expected_outputs=["public_response"],
        fallback_paths=["ask_for_required_input", "blocked_with_reason"],
    )
```

- [ ] **Step 4: Normalize skill payloads**

In `core/agent/skills.py`, add `skill_id` and keep `name` equal to the same stable id for every registry entry. Add this helper below `select_skills()`:

```python
def public_skill_selection(skill: dict, goal_id: str, plan_id: str) -> dict:
    return {
        "skill_id": str(skill.get("skill_id") or skill.get("name") or ""),
        "name": str(skill.get("name") or skill.get("skill_id") or ""),
        "version": str(skill.get("version") or ""),
        "goal_id": str(goal_id or ""),
        "plan_id": str(plan_id or ""),
        "procedure_steps": [str(item) for item in list(skill.get("procedure_steps") or [])[:20]],
    }
```

- [ ] **Step 5: Integrate idempotent context creation**

Import `OpsGoal`, `build_goal`, `build_plan`, `select_skills`, `public_skill_selection`, and `public_reasoning_summary` in `core/agent/service.py`. Add this method to `AgentService`:

```python
def _ensure_turn_product_context(self, turn_id: str) -> dict:
    turn = self.store.get_turn(turn_id)
    goal_event = self.store.get_latest_event(turn_id, "goal_identified")
    if goal_event is None:
        goal = build_goal(turn).model_dump(mode="json")
        goal_event = self.store.append_event_once(turn_id, "goal_identified", goal, f"goal:{turn_id}")
    goal = dict(goal_event["payload"])

    selected = select_skills(goal)
    plan_event = self.store.get_latest_event(turn_id, "plan_created")
    if plan_event is None:
        plan = build_plan(OpsGoal.model_validate(goal), selected).model_dump(mode="json")
        plan_event = self.store.append_event_once(turn_id, "plan_created", plan, f"plan:{turn_id}")
    plan = dict(plan_event["payload"])

    skills = []
    for skill in selected:
        payload = public_skill_selection(skill, goal["goal_id"], plan["plan_id"])
        event = self.store.append_event_once(
            turn_id,
            "skill_selected",
            payload,
            f"skill:{turn_id}:{payload['skill_id']}:{payload['version']}",
        )
        skills.append(dict(event["payload"]))

    trace = public_reasoning_summary(goal, skills, plan)
    trace.update({
        "trace_id": f"trace:reasoning:{turn_id}",
        "session_id": turn["session_id"],
        "turn_id": turn_id,
        "goal_id": goal["goal_id"],
    })
    trace_event = self.store.append_event_once(
        turn_id,
        "reasoning_summary",
        trace,
        f"trace:reasoning:{turn_id}",
    )
    return {"goal": goal, "plan": plan, "skills": skills, "reasoning_summary": trace_event["payload"]}
```

Call it once at the end of `create_turn()` before returning the turn. In `worker_bootstrap()`, call it after loading the turn and add these public fields to the returned object:

```python
context = self._ensure_turn_product_context(turn_id)

"goal": context["goal"],
"plan": context["plan"],
"skills": context["skills"],
```

The `worker_bootstrap()` call is the crash-repair path: if turn creation stopped after only one lifecycle event, stable idempotency keys fill the remaining events without duplication.

- [ ] **Step 6: Run GREEN and bootstrap regressions**

Run:

```bash
PYTHONPATH=. venv/bin/python -m unittest \
  tests.test_agent_goal_plan_review \
  tests.test_agent_goals_skills_trace \
  tests.test_agent_api -v
```

Expected: all tests pass; existing trust/tool bootstrap fields remain unchanged.

- [ ] **Step 7: Commit Task 2**

```bash
git add \
  core/agent/planner.py \
  core/agent/goals.py \
  core/agent/skills.py \
  core/agent/public_trace.py \
  core/agent/service.py \
  tests/test_agent_goal_plan_review.py \
  tests/test_agent_api.py
git diff --cached --check
git commit -m "feat(agent): persist goal plan and skill lifecycle"
```

---

### Task 3: Project Toolchain Trace from Stored Tool Calls

**Files:**

- Create: `tests/test_agent_public_trace_projection.py`
- Modify: `core/agent/public_trace.py`
- Modify: `core/agent/service.py`
- Test: `tests/test_agent_public_trace_projection.py`

**Interfaces:**

- Produces: `project_toolchain_trace(store, tool_call_id) -> dict`.
- Projection input is only `AgentStore` plus `tool_call_id`; callers cannot pass status, output, or error.
- `running`, `completed`, and `failed` public states are derived from `agent_tool_calls.status`.
- Produces one idempotent event per `tool_call_id + persisted status`.

- [ ] **Step 1: Write the failing projection tests**

Create `tests/test_agent_public_trace_projection.py`:

```python
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.agent.models import ModelRef
from core.agent.public_trace import project_toolchain_trace
from core.agent.store import AgentStore


class AgentPublicTraceProjectionTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.store = AgentStore(Path(self.tmpdir.name) / "agent-runtime.db")
        self.addCleanup(self.store.close)
        self.session = self.store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.turn = self.store.create_turn(self.session["session_id"], "trace", "auto", self.session["model_ref"])

    def test_projection_status_can_only_follow_persisted_tool_call(self):
        self.store.begin_tool_call(
            self.turn["turn_id"], "call-trace", "knowledge.search",
            {"query": "token=secret /Users/alice/private"}, "idem-trace",
        )
        running = project_toolchain_trace(self.store, "call-trace")
        self.assertEqual(running["items"][0]["status"], "running")
        self.assertNotIn("secret", str(running))
        self.assertNotIn("/Users/alice", str(running))

        self.store.complete_tool_call("call-trace", {"status": "completed", "result_count": 1})
        completed = project_toolchain_trace(self.store, "call-trace")
        self.assertEqual(completed["items"][0]["status"], "completed")

    def test_failed_projection_uses_persisted_error(self):
        self.store.begin_tool_call(
            self.turn["turn_id"], "call-failed", "scripts.search", {"query": "missing"}, "idem-failed",
        )
        self.store.fail_tool_call("call-failed", "token=private /tmp/catalog")
        trace = project_toolchain_trace(self.store, "call-failed")
        self.assertEqual(trace["items"][0]["status"], "failed")
        self.assertNotIn("private", str(trace))
        self.assertNotIn("/tmp/catalog", str(trace))
```

- [ ] **Step 2: Run the tests and verify RED**

Run:

```bash
PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_public_trace_projection -v
```

Expected: import failure because the store-backed projector does not exist.

- [ ] **Step 3: Replace caller-owned trace status with store projection**

Keep `redact_public()` and `public_reasoning_summary()` in `core/agent/public_trace.py`. Replace `toolchain_trace_item()` with this implementation:

```python
def _public_tool_status(status: str) -> str:
    value = str(status or "").strip().lower()
    if value in {"completed", "failed", "running", "blocked", "skipped"}:
        return value
    if value in {"pending", "dispatched"}:
        return "running"
    return "blocked"


def _collect_output_refs(value) -> list[str]:
    refs: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"output_ref", "run_ref", "artifact_ref"} and isinstance(item, str) and item:
                refs.append(item)
            refs.extend(_collect_output_refs(item))
    elif isinstance(value, list):
        for item in value:
            refs.extend(_collect_output_refs(item))
    return list(dict.fromkeys(refs))[:20]


def project_toolchain_trace(store, tool_call_id: str) -> dict:
    call = store.get_tool_call(tool_call_id)
    turn = store.get_turn(call["turn_id"])
    goal_event = store.get_latest_event(call["turn_id"], "goal_identified")
    status = _public_tool_status(call.get("status"))
    safe_error = str(redact_public(call.get("error") or ""))
    summary = f"{call['tool_name']} {status}"
    if safe_error:
        summary = f"{summary}: {safe_error[:240]}"
    return {
        "trace_id": f"trace:tool:{tool_call_id}:{status}",
        "session_id": turn["session_id"],
        "turn_id": call["turn_id"],
        "goal_id": str((goal_event or {}).get("payload", {}).get("goal_id") or ""),
        "kind": "toolchain_trace",
        "title": "工具执行轨迹",
        "summary": summary,
        "items": [{
            "item_id": tool_call_id,
            "label": call["tool_name"],
            "purpose": f"执行 {call['tool_name']}",
            "source": "tool_call",
            "status": status,
            "canonical_tool": call["tool_name"],
            "safe_args_summary": redact_public(call.get("input") or {}),
            "evidence_refs": [],
            "output_refs": _collect_output_refs(call.get("output") or {}),
            "review_refs": [],
            "approval_id": "",
            "risk_summary": "",
        }],
    }
```

- [ ] **Step 4: Persist trace events around the existing tool lifecycle**

Add this helper to `AgentService`:

```python
def _project_tool_trace(self, tool_call_id: str) -> dict:
    payload = project_toolchain_trace(self.store, tool_call_id)
    return self.store.append_event_once(
        payload["turn_id"],
        "toolchain_trace",
        payload,
        payload["trace_id"],
    )
```

In `execute_tool()` call `_project_tool_trace(tool_call_id)`:

1. Immediately after `begin_tool_call()` returns `should_dispatch=True`.
2. Immediately after `complete_tool_call()`.
3. Immediately after `fail_tool_call()` succeeds, before re-raising the original exception.

Do not project a new event for `replay_completed_tool_call()`: the idempotent terminal trace already exists. If historical data lacks it, call `_project_tool_trace(replayed["tool_call_id"])` once before returning the replay.

- [ ] **Step 5: Run GREEN and tool regression tests**

Run:

```bash
PYTHONPATH=. venv/bin/python -m unittest \
  tests.test_agent_public_trace_projection \
  tests.test_agent_api \
  tests.test_agent_author_tools \
  tests.test_agent_general_p0_contract -v
```

Expected: all tests pass; every newly executed tool has a stored running trace and exactly one terminal trace.

- [ ] **Step 6: Commit Task 3**

```bash
git add core/agent/public_trace.py core/agent/service.py tests/test_agent_public_trace_projection.py tests/test_agent_api.py
git diff --cached --check
git commit -m "feat(agent): project public trace from gateway state"
```

---

### Task 4: Generate an Auditable OpsReview on Every Terminal Path

**Files:**

- Create: `core/agent/soul_policy.py`
- Create: `core/agent/review.py`
- Modify: `core/agent/service.py`
- Modify: `tests/test_agent_goal_plan_review.py`
- Modify: `tests/test_agent_turn_lifecycle.py`

**Interfaces:**

- Produces: `evaluate_completion(goal, events, tool_calls) -> dict` with `can_claim_success`, `principles_checked`, `violations`, and `persona_notes`.
- Produces: `build_ops_review(store, turn_id, terminal_status) -> OpsReview`.
- Produces: `AgentService._ensure_ops_review(turn_id, status) -> dict` using idempotency key `ops-review:{turn_id}`.
- `finish_turn()` backfills the review for an already-terminal turn and creates exactly one review for new terminal transitions.

- [ ] **Step 1: Add failing completion/review tests**

Append these tests to `tests/test_agent_goal_plan_review.py`:

```python
def test_onboarding_cannot_claim_completed_without_gateway_evidence(self):
    turn = self.service.create_turn(
        self.session["session_id"], "这个页面以后要能自动导出", "auto", self.session["model_ref"],
    )

    with self.assertRaisesRegex(Exception, "evidence"):
        import asyncio
        asyncio.run(self.service.settle_turn(turn["turn_id"], "completed"))

    self.assertNotEqual(self.store.get_turn(turn["turn_id"])["status"], "completed")


def test_cancel_creates_exactly_one_ops_review_and_repeated_finish_replays_it(self):
    import asyncio

    turn = self.service.create_turn(
        self.session["session_id"], "这个页面以后要能自动导出", "auto", self.session["model_ref"],
    )
    asyncio.run(self.service.cancel_turn(turn["turn_id"]))
    asyncio.run(self.service.cancel_turn(turn["turn_id"]))

    reviews = [event for event in self.store.list_events(turn["turn_id"]) if event["type"] == "ops_review"]
    evidence = [event for event in self.store.list_events(turn["turn_id"]) if event["type"] == "evidence_chain"]
    self.assertEqual(len(reviews), 1)
    self.assertEqual(len(evidence), 1)
    self.assertEqual(reviews[0]["payload"]["outcome"], "cancelled")
    self.assertEqual(reviews[0]["payload"]["goal_id"], f"goal:{turn['turn_id']}")
```

Add a recovery assertion to the existing interrupted-turn test in `tests/test_agent_turn_lifecycle.py`:

```python
review = self.store.get_latest_event(turn["turn_id"], "ops_review")
self.assertIsNotNone(review)
self.assertEqual(review["payload"]["outcome"], "interrupted")
self.assertIn("backend_restarted", " ".join(review["payload"]["findings"]))
```

- [ ] **Step 2: Run the tests and verify RED**

Run:

```bash
PYTHONPATH=. venv/bin/python -m unittest \
  tests.test_agent_goal_plan_review \
  tests.test_agent_turn_lifecycle -v
```

Expected: review assertions fail and onboarding completion is not yet evidence-gated.

- [ ] **Step 3: Implement the auditable soul-policy check**

Create `core/agent/soul_policy.py`:

```python
from __future__ import annotations


ONBOARDING_REQUIRED_TOOLS = {"browser.observe", "knowledge.search", "scripts.search"}


def evaluate_completion(goal: dict, events: list[dict], tool_calls: list[dict]) -> dict:
    event_types = {str(event.get("type") or "") for event in events}
    completed_tools = {
        str(call.get("tool_name") or "")
        for call in tool_calls
        if str(call.get("status") or "") == "completed"
    }
    violations: list[str] = []
    if str(goal.get("domain") or "") == "onboarding":
        missing_tools = sorted(ONBOARDING_REQUIRED_TOOLS - completed_tools)
        if missing_tools:
            violations.append(f"missing completed tools: {', '.join(missing_tools)}")
        if not ({"explore_findings", "explore_choice_required", "explore_one_off_completed"} & event_types):
            violations.append("missing persisted explore review evidence")
    return {
        "can_claim_success": not violations,
        "principles_checked": ["evidence_first", "no_fake_success", "approval_respect"],
        "violations": violations,
        "persona_notes": [
            "Evidence-first completion was checked against Gateway events and tool calls.",
            "Tool completion was not inferred from assistant text.",
        ],
    }
```

- [ ] **Step 4: Implement deterministic OpsReview aggregation**

Create `core/agent/review.py`:

```python
from __future__ import annotations

from core.agent.models import OpsReview
from core.agent.soul_policy import evaluate_completion


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(item for item in values if item))


def _output_refs(value) -> list[str]:
    refs: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"output_ref", "run_ref", "artifact_ref"} and isinstance(item, str):
                refs.append(item)
            refs.extend(_output_refs(item))
    elif isinstance(value, list):
        for item in value:
            refs.extend(_output_refs(item))
    return _unique(refs)


def build_ops_review(store, turn_id: str, terminal_status: str) -> OpsReview:
    turn = store.get_turn(turn_id)
    events = store.list_events(turn_id)
    tool_calls = store.list_tool_calls_for_turn(turn_id)
    goal_event = store.get_latest_event(turn_id, "goal_identified")
    plan_event = store.get_latest_event(turn_id, "plan_created")
    goal = dict((goal_event or {}).get("payload") or {})
    plan = dict((plan_event or {}).get("payload") or {})
    policy = evaluate_completion(goal, events, tool_calls)
    explore = store.get_explore_review_for_turn(turn_id)
    outcome = "failed" if str(terminal_status or "") == "expired" else str(terminal_status or "failed")
    if outcome == "completed" and explore and explore.get("state") == "one_off_completed":
        outcome = "one_off_completed"
    if outcome == "completed" and explore and explore.get("state") == "installed":
        outcome = "solidified"
    evidence_refs = _unique([
        event["event_id"]
        for event in events
        if event["type"] in {
            "toolchain_trace", "explore_findings", "explore_choice_required",
            "explore_one_off_completed", "result_files", "workspace_diff", "shell_task",
        }
    ])
    output_refs = _unique([
        ref
        for call in tool_calls
        for ref in _output_refs(call.get("output") or {})
    ])
    skills = [
        dict(event["payload"])
        for event in events
        if event["type"] == "skill_selected"
    ]
    findings = [f"turn finished with status {terminal_status}"]
    checkpoint = turn.get("checkpoint") if isinstance(turn.get("checkpoint"), dict) else {}
    reason = str(
        checkpoint.get("cancel_reason")
        or checkpoint.get("interrupt_reason")
        or checkpoint.get("error")
        or checkpoint.get("recovery_reason")
        or ""
    )
    if reason:
        findings.append(reason)
    findings.extend(str(item) for item in policy["violations"])
    return OpsReview(
        review_id=f"review:{turn_id}",
        goal_id=str(goal.get("goal_id") or f"goal:{turn_id}"),
        plan_id=str(plan.get("plan_id") or f"plan:{turn_id}"),
        outcome=outcome,
        evidence_refs=evidence_refs,
        output_refs=output_refs,
        findings=_unique(findings),
        decisions=[f"terminal status accepted from Gateway: {terminal_status}"],
        persona_notes=list(policy["persona_notes"]),
        skill_trace=[
            {"skill_id": str(item.get("skill_id") or ""), "version": str(item.get("version") or "")}
            for item in skills
        ],
        memory_writes=[],
        next_actions=["Review blocked findings before the next execution"] if policy["violations"] else [],
        reusable_workflow_candidates=[],
    )
```

- [ ] **Step 5: Integrate review generation into every finish path**

Add these methods to `AgentService`:

```python
def _assert_soul_policy_allows_completion(self, turn_id: str) -> None:
    goal_event = self.store.get_latest_event(turn_id, "goal_identified")
    goal = dict((goal_event or {}).get("payload") or {})
    policy = evaluate_completion(goal, self.store.list_events(turn_id), self.store.list_tool_calls_for_turn(turn_id))
    if not policy["can_claim_success"]:
        raise AgentStateConflict(turn_id, "evidence_missing", {"gateway_evidence_complete"})


def _ensure_ops_review(self, turn_id: str, terminal_status: str) -> dict:
    review = build_ops_review(self.store, turn_id, terminal_status).model_dump(mode="json")
    review_event = self.store.append_event_once(turn_id, "ops_review", review, f"ops-review:{turn_id}")
    trace = {
        "trace_id": f"trace:evidence:{turn_id}",
        "session_id": self.store.get_turn(turn_id)["session_id"],
        "turn_id": turn_id,
        "goal_id": review["goal_id"],
        "kind": "evidence_chain",
        "title": "任务证据链",
        "summary": f"复盘包含 {len(review['evidence_refs'])} 条事件证据和 {len(review['output_refs'])} 个产物引用。",
        "items": [],
        "review_id": review["review_id"],
        "evidence_refs": review["evidence_refs"],
        "output_refs": review["output_refs"],
    }
    self.store.append_event_once(turn_id, "evidence_chain", trace, trace["trace_id"])
    return review_event
```

In `_finish_turn_locked()`:

1. Call `_ensure_turn_product_context(command.turn_id)` immediately after loading the turn.
2. When `command.status == "completed"` and the turn is not terminal, call `_assert_soul_policy_allows_completion()` after existing pending-intent/approval/run checks and before changing turn status.
3. In the `already_terminal` branch, call `_ensure_ops_review(command.turn_id, turn["status"])` before returning.
4. After `transition_turn()` and attachment cleanup, call `_ensure_ops_review(command.turn_id, result["status"])` before returning.

This ordering preserves existing terminal cleanup and makes repeated finish calls repair a missing review without duplicating it.

- [ ] **Step 6: Run GREEN and lifecycle regressions**

Run:

```bash
PYTHONPATH=. venv/bin/python -m unittest \
  tests.test_agent_goal_plan_review \
  tests.test_agent_turn_lifecycle \
  tests.test_agent_api \
  tests.test_agent_author_tools -v
```

Expected: all tests pass; cancellation, interruption, recovery, and duplicate finish each leave one OpsReview.

- [ ] **Step 7: Commit Task 4**

```bash
git add \
  core/agent/soul_policy.py \
  core/agent/review.py \
  core/agent/service.py \
  tests/test_agent_goal_plan_review.py \
  tests/test_agent_turn_lifecycle.py
git diff --cached --check
git commit -m "feat(agent): generate evidence backed ops reviews"
```

---

### Task 5: Add Dedicated Python and JavaScript Public DTO Allowlists

**Files:**

- Modify: `core/agent/event_dto.py`
- Modify: `app/src/agentEventDto.js`
- Create: `tests/test_agent_event_dto.py`
- Modify: `app/src/agentEventDto.test.js`

**Interfaces:**

- Adds known public event types: `goal_identified`, `plan_created`, `skill_selected`, `reasoning_summary`, `toolchain_trace`, `evidence_chain`, `ops_review`.
- Python and JS use the same field allowlists and recursive redaction.
- These events no longer pass through the generic unknown-event branch.

- [ ] **Step 1: Write Python and JS failing DTO tests**

Create `tests/test_agent_event_dto.py` with the existing Python DTO entry point:

```python
import json
import unittest

from core.agent.event_dto import public_agent_event


class AgentLifecycleEventDtoTests(unittest.TestCase):
    def test_product_lifecycle_events_use_dedicated_public_allowlist(self):
        event = public_agent_event({
            "event_id": "event-1",
            "turn_id": "turn-1",
            "sequence": 1,
            "type": "toolchain_trace",
            "payload": {
                "trace_id": "trace-1",
                "goal_id": "goal-1",
                "kind": "toolchain_trace",
                "title": "工具执行轨迹",
                "summary": "读取 /Users/alice/.env token=private",
                "items": [{
                    "item_id": "call-1",
                    "canonical_tool": "knowledge.search",
                    "status": "completed",
                    "safe_args_summary": {"query": "cookie=private"},
                    "provider_payload": {"hidden": True},
                }],
                "system_prompt": "hidden",
            },
        })
        rendered = json.dumps(event, ensure_ascii=False)
        self.assertIn("toolchain_trace", rendered)
        self.assertNotIn("/Users/alice", rendered)
        self.assertNotIn("private", rendered)
        self.assertNotIn("provider_payload", rendered)
        self.assertNotIn("system_prompt", rendered)


if __name__ == "__main__":
    unittest.main()
```

Add the JS parity test to `app/src/agentEventDto.test.js`:

```javascript
test('product lifecycle events use dedicated allowlists and redact nested trace data', () => {
  const event = normalizeAgentEventForRenderer({
    event_id: 'event-1', turn_id: 'turn-1', sequence: 1, type: 'toolchain_trace',
    payload: {
      trace_id: 'trace-1', goal_id: 'goal-1', kind: 'toolchain_trace',
      title: '工具执行轨迹', summary: '读取 /Users/alice/.env token=private',
      items: [{
        item_id: 'call-1', canonical_tool: 'knowledge.search', status: 'completed',
        safe_args_summary: { query: 'cookie=private' }, provider_payload: { hidden: true },
      }],
      system_prompt: 'hidden',
    },
  })
  const rendered = JSON.stringify(event)
  assert.match(rendered, /toolchain_trace/)
  assert.doesNotMatch(rendered, /\/Users\/alice|private|provider_payload|system_prompt/)
})
```

- [ ] **Step 2: Run the tests and verify RED**

Run:

```bash
PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_event_dto -v
node --test app/src/agentEventDto.test.js
```

Expected: the lifecycle events are unknown or leak fields because they lack dedicated allowlists.

- [ ] **Step 3: Add exact event and payload allowlists in both languages**

Add these event names to `KNOWN_EVENT_TYPES` in both DTO files:

```text
goal_identified
plan_created
skill_selected
reasoning_summary
toolchain_trace
evidence_chain
ops_review
```

Add these exact public keys to the existing payload-key sets, preserving each file's native set syntax:

```text
goal_id, plan_id, review_id, trace_id, skill_id, name, version,
domain, user_text, target_platforms, target_objects, desired_outcome,
success_criteria, status, steps, step_id, label, canonical_tool,
evidence_requirements, required_inputs, approval_points, expected_outputs,
fallback_paths, procedure_steps, kind, title, summary, items, item_id,
purpose, source, safe_args_summary, evidence_refs, output_refs, review_refs,
approval_id, risk_summary, outcome, findings, decisions, persona_notes,
skill_trace, memory_writes, next_actions, reusable_workflow_candidates,
principles_checked, can_claim_success
```

Add a dedicated lifecycle branch before the generic `KNOWN_EVENT_TYPES` branch. It must recursively sanitize `steps`, `items`, `skill_trace`, and `memory_writes`, retain only keys in the lifecycle set, and call the existing forbidden-key/string-redaction helpers for every nested value. Do not add `system_prompt`, `provider_payload`, raw `input`, raw `output`, `path`, `target_id`, runtime generations, tokens, or credentials to any allowlist.

- [ ] **Step 4: Run GREEN and Python/JS parity tests**

Run:

```bash
PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_event_dto tests.test_agent_api -v
node --test app/src/agentEventDto.test.js
```

Expected: all tests pass; Python and JS normalized JSON retain the same lifecycle fields and redact the same sensitive strings.

- [ ] **Step 5: Commit Task 5**

```bash
git add core/agent/event_dto.py app/src/agentEventDto.js tests/test_agent_event_dto.py app/src/agentEventDto.test.js
git diff --cached --check
git commit -m "feat(agent): expose safe lifecycle event contracts"
```

---

### Task 6: Validate the Batch and Record the Remaining Gates

**Files:**

- Create: `docs/superpowers/verification/2026-07-17-crawshrimp-general-agent-authoritative-lifecycle.md`
- Modify: only test/source files needed to fix findings from the commands below.

**Interfaces:**

- Produces a local commit on `codex/agent-browser-workspace`.
- Produces an explicit limitation statement: no CapabilityGraph, no explore binding, no complete onboarding, no renderer cards, no live L2.
- Preserves the untracked handoff file outside the commit.

- [ ] **Step 1: Recheck live-state ownership before validation**

Run:

```bash
git status --short --branch
git rev-parse HEAD
git reflog -5
ps -eo pid,ppid,command | rg -F ".worktrees/agent-browser-workspace" || true
```

Expected: HEAD contains only this plan's Task 1-5 commits after `a0884de3`; no unrelated process owns the worktree; the original handoff file is still untracked and unchanged.

- [ ] **Step 2: Run the new focused RED/GREEN suite as one bundle**

```bash
PYTHONPATH=. venv/bin/python -m unittest \
  tests.test_agent_goal_plan_review \
  tests.test_agent_public_trace_projection \
  tests.test_agent_event_dto \
  tests.test_agent_turn_lifecycle \
  tests.test_agent_store \
  tests.test_agent_api -v
```

Expected: all tests pass.

- [ ] **Step 3: Run the existing handoff baseline**

```bash
PYTHONPATH=. venv/bin/python -m unittest \
  tests.test_agent_goals_skills_trace \
  tests.test_agent_memory_persona \
  tests.test_agent_schedule_tools \
  tests.test_agent_general_p0_contract -v
```

Expected: `Ran 15 tests ... OK` or a larger count if focused files gained tests.

- [ ] **Step 4: Run the broader backend regression gate**

```bash
PYTHONPATH=. venv/bin/python -m unittest \
  tests.test_agent_trust \
  tests.test_agent_workspace_tools \
  tests.test_agent_shell_tools \
  tests.test_agent_goals_skills_trace \
  tests.test_agent_memory_persona \
  tests.test_agent_schedule_tools \
  tests.test_agent_tool_harness \
  tests.test_agent_store \
  tests.test_agent_api \
  tests.test_agent_author_tools \
  tests.test_agent_browser_binding \
  tests.test_agent_general_p0_contract \
  tests.test_task_schedules_data_sink \
  tests.test_task_schedules_api \
  tests.test_task_schedules_scheduler -v
```

Expected: all tests pass. Do not interpret this as complete onboarding or live-browser proof.

- [ ] **Step 5: Run the worker/renderer DTO regression gate**

```bash
node --test \
  app/agent-worker/src/runtimeAdapter.test.mjs \
  app/agent-worker/src/capabilityBroker.test.mjs \
  app/agent-worker/src/intentPlanner.test.mjs \
  app/src/renderer/utils/agentWorkbenchState.test.js \
  app/src/renderer/components/AgentPermissionCard.test.js \
  app/src/renderer/components/AgentShellCard.test.js \
  app/src/renderer/components/AgentDiffCard.test.js \
  app/src/agentEventDto.test.js \
  app/src/renderer/views/AgentWorkbench.permission.test.js \
  app/src/renderer/components/AgentThread.source.test.js
```

Expected: all tests pass.

- [ ] **Step 6: Run syntax and diff guards**

```bash
PYTHONPATH=. venv/bin/python -m py_compile \
  core/agent/models.py \
  core/agent/planner.py \
  core/agent/review.py \
  core/agent/soul_policy.py \
  core/agent/public_trace.py \
  core/agent/store.py \
  core/agent/service.py \
  core/agent/event_dto.py \
  core/api_server.py

node --check app/src/agentEventDto.js
git diff --check
```

Expected: every command exits 0.

- [ ] **Step 7: Write the verification artifact**

Create `docs/superpowers/verification/2026-07-17-crawshrimp-general-agent-authoritative-lifecycle.md` with these exact sections and replace bracketed result values with the command output from Steps 2-6:

```markdown
# Crawshrimp General Agent Authoritative Lifecycle Verification

Branch: `codex/agent-browser-workspace`
Baseline: `a0884de316c0f79431603810fd200523cf06fa79`

## Verified

- Goal/Plan/Skill lifecycle events are idempotent and available in worker bootstrap.
- Toolchain terminal status is projected from `agent_tool_calls`.
- Completed onboarding goals require Gateway evidence.
- Completed/cancelled/interrupted/failed turns produce one OpsReview and evidence chain.
- Python and JavaScript public DTOs use dedicated allowlists and redact nested secrets/paths.

## Commands and Results

- Focused backend: `PASS`
- Existing 15-test baseline: `PASS`
- Broader backend: `PASS`
- Worker/renderer: `PASS`
- Syntax/diff guards: `PASS`

## Not Verified

- CapabilityGraph is not implemented in this batch.
- The onboarding explore BrowserBinding acquisition path is not implemented.
- The full one_off/solidify FakeRuntimeBridge pipeline is not run.
- Goal/Plan/Skill/Trace/OpsReview renderer cards are not implemented.
- Memory feedback, rollback/hooks/sandbox, schedule/heartbeat product flow, P4 composition, and live L2 are not run.

## Next Gate

Implement Gateway CapabilityGraph and the explicit turn-owned explore BrowserBinding path before the full onboarding pipeline.
```

- [ ] **Step 8: Commit the verification artifact**

```bash
git add docs/superpowers/verification/2026-07-17-crawshrimp-general-agent-authoritative-lifecycle.md
git diff --cached --check
git commit -m "test(agent): verify authoritative lifecycle"
```

Do not stage the original untracked handoff file.

---

## Plan Self-Review

**Spec coverage:**

- Goal Layer: Task 2 creates and persists the P0 goal from the initiating turn.
- Planner Layer: Task 2 creates the fixed visible onboarding plan and approval points.
- Skill Layer: Task 2 records exact skill ids and versions.
- Soul Policy: Task 4 makes evidence-first/no-fake-success auditable before completion.
- Review Layer: Task 4 builds one evidence-backed OpsReview for every terminal path.
- Public Trace: Task 3 derives tool status from stored Gateway tool calls; Task 5 exposes dedicated safe DTOs.
- Recovery: Tasks 2 and 4 use deterministic ids/idempotency keys so bootstrap and repeated finish repair partial lifecycle state.
- Gateway authority: all new durable state is in `agent_events` / `agent_tool_calls`; worker and renderer cannot write terminal truth.
- Conversation-first UI: this plan only creates consumable public events; the renderer plan follows after CapabilityGraph/onboarding contracts are stable.

**Deliberate deferrals:**

- Dedicated goal/plan/review/trace tables are deferred because the current spec permits P0 event payloads and the event contract needs proof first.
- CapabilityGraph is the next backend plan because planner matching and schedule stability depend on it.
- BrowserBinding acquisition is a mandatory design/implementation gate before onboarding E2E; `focused_binding_id` is never an execution fallback.
- Full onboarding, renderer cards, memory management, P1 rollback/hooks/sandbox, P3 schedule/heartbeat, P4 composition, and L2 each remain separate independently testable batches.

**Completeness check:**

- Implementation tasks contain exact files, interfaces, commands, expected outcomes, and code blocks.
- The verification document is written only after all listed commands pass; a failure stops the task before the verification commit.

**Type consistency:**

- Goal ids are `goal:{turn_id}`.
- Plan ids are `plan:{turn_id}`.
- Review ids are `review:{turn_id}`.
- Reasoning trace ids are `trace:reasoning:{turn_id}`.
- Tool trace ids are `trace:tool:{tool_call_id}:{persisted_status}`.
- Evidence trace ids are `trace:evidence:{turn_id}`.
- Store helper names and event names are identical in all tasks.
