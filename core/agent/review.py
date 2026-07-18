from __future__ import annotations

import re

from core.agent.memory import OpsMemoryService, SensitiveMemoryRejected, is_sensitive_memory_key
from core.agent.models import OpsReview
from core.agent.onboarding import OnboardingCoordinator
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


def _memory_key(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]+", "-", str(value or "").strip().lower()).strip("-")[:80]


def _review_memory_candidates(events: list[dict], review_id: str) -> list[dict]:
    rows: list[dict] = []
    for event in events:
        if event["type"] != "explore_findings":
            continue
        payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
        target = str(payload.get("target_summary") or "").strip()
        if target:
            rows.append({"scope": "page", "kind": "page_pattern", "key": "target-summary", "content": target})
        site = str(payload.get("site_summary") or "").strip()
        if site:
            rows.append({"scope": "workflow", "kind": "workflow", "key": "site-summary", "content": site})
        for index, item in enumerate(payload.get("observed_constraints") or []):
            text = str(item or "").strip()
            if text:
                rows.append({"scope": "workflow", "kind": "failure_pattern", "key": f"constraint-{index}", "content": text})
        params = payload.get("proposed_params") if isinstance(payload.get("proposed_params"), dict) else {}
        adapter_id = str(params.get("adapter_id") or "").strip()
        if adapter_id:
            rows.append({"scope": "adapter", "kind": "workflow", "key": f"adapter-{adapter_id}", "content": f"可复用 adapter: {adapter_id}"})
        for key, value in sorted(params.items()):
            if str(key).startswith("field_") and not is_sensitive_memory_key(str(key)):
                text = str(value or "").strip()
                if text:
                    rows.append({"scope": "field", "kind": "field_knowledge", "key": str(key), "content": text})
    unique: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for row in rows:
        dedupe = (row["scope"], _memory_key(row["key"] or row["content"]))
        if dedupe in seen:
            continue
        seen.add(dedupe)
        unique.append({
            **row,
            "idempotency_key": f"memory:{review_id}:{row['scope']}:{_memory_key(row['key'] or row['content'])}",
        })
    return unique[:8]


def _persist_review_memories(store, turn: dict, events: list[dict], review_id: str, goal_id: str) -> list[dict]:
    service = OpsMemoryService(store, turn["session_id"])
    writes: list[dict] = []
    for candidate in _review_memory_candidates(events, review_id):
        try:
            memory = service.remember(
                candidate["content"],
                scope=candidate["scope"],
                kind=candidate["kind"],
                confidence=0.8,
                source_goal_id=goal_id,
                source_review_id=review_id,
                provenance={"source": "ops_review", "event_type": "explore_findings", "key": candidate["key"]},
                idempotency_key=candidate["idempotency_key"],
            )
        except (SensitiveMemoryRejected, ValueError):
            continue
        writes.append({
            "memory_id": memory["memory_id"],
            "scope": memory["scope"],
            "memory_type": memory["memory_type"],
            "source_review_id": review_id,
        })
    return writes


def build_ops_review(store, turn_id: str, terminal_status: str) -> OpsReview:
    turn = store.get_turn(turn_id)
    events = store.list_events(turn_id)
    tool_calls = store.list_tool_calls_for_turn(turn_id)
    goal_event = store.get_latest_event(turn_id, "goal_identified")
    plan_event = store.get_latest_event(turn_id, "plan_created")
    goal = dict((goal_event or {}).get("payload") or {})
    plan = dict((plan_event or {}).get("payload") or {})
    reduced_plan = store.reduce_plan_steps(turn_id) if hasattr(store, "reduce_plan_steps") else {}
    onboarding_snapshot = None
    if str(goal.get("domain") or "") == "onboarding":
        onboarding_snapshot = OnboardingCoordinator(store).snapshot(turn_id)
    policy = evaluate_completion(goal, events, tool_calls, onboarding_snapshot)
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
            "plan_step_updated", "analysis_source",
        }
    ])
    output_refs = _unique([
        ref
        for call in tool_calls
        for ref in _output_refs(call.get("output") or {})
    ] + [
        ref
        for step in reduced_plan.values()
        for ref in (step.get("output_refs") or [])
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
    if reduced_plan:
        findings.append(
            "reduced plan: "
            + ", ".join(f"{item['step_id']}={item['status']}" for item in reduced_plan.values())
        )
    review_id = f"review:{turn_id}"
    goal_id = str(goal.get("goal_id") or f"goal:{turn_id}")
    memory_writes = _persist_review_memories(store, turn, events, review_id, goal_id)
    return OpsReview(
        review_id=review_id,
        goal_id=goal_id,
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
        memory_writes=memory_writes,
        next_actions=["Review blocked findings before the next execution"] if policy["violations"] else [],
        reusable_workflow_candidates=[],
    )
