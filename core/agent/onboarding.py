from __future__ import annotations


REQUIRED_TOOL_ORDER = ("browser.observe", "knowledge.search", "scripts.search")
TERMINAL_REVIEW_STATES = {"one_off_completed", "installed"}


class OnboardingCoordinator:
    def __init__(self, store):
        self.store = store

    def snapshot(self, turn_id: str) -> dict:
        events = self.store.list_events(turn_id)
        tool_calls = self.store.list_tool_calls_for_turn(turn_id)
        review = self.store.get_explore_review_for_turn(turn_id)
        binding_event = self._active_explore_binding_event(events)
        binding = dict((binding_event or {}).get("payload") or {}) if binding_event else None
        ordered_tools, tool_missing = self._ordered_tools(tool_calls, binding_event)
        search_tool_call_id = str((ordered_tools[-1] if not tool_missing and ordered_tools else {}).get("tool_call_id") or "")
        match_event = self._latest_confirmed_match(events, search_tool_call_id)
        match = dict((match_event or {}).get("payload") or {})
        fit = str(match.get("fit") or "")

        missing_steps: list[str] = []
        if binding is None:
            missing_steps.append("explore_binding")
        missing_steps.extend(tool_missing)
        if match_event is None:
            missing_steps.append(
                "post_search_capability_match_summary"
                if search_tool_call_id
                else "capability_match_summary"
            )

        ready_for_review = not missing_steps
        recommendation = "reuse" if fit == "fully_satisfies" else ("author_or_one_off" if ready_for_review else "")
        allowed_choices = ["one_off", "solidify"] if ready_for_review and fit != "fully_satisfies" else []
        review_state = str((review or {}).get("state") or "")
        choice = str((review or {}).get("choice") or "")
        review_findings = (review or {}).get("findings") if isinstance((review or {}).get("findings"), dict) else {}
        if review is not None:
            frozen_recommendation = str(review_findings.get("_recommendation") or "")
            frozen_choices = review_findings.get("_allowed_choices")
            if frozen_recommendation:
                recommendation = frozen_recommendation
            if isinstance(frozen_choices, list):
                allowed_choices = [
                    item for item in frozen_choices
                    if item in {"one_off", "solidify"}
                ]
        if review_state in TERMINAL_REVIEW_STATES or choice:
            allowed_choices = []

        return {
            "turn_id": turn_id,
            "evidence": {
                "explore_binding": binding,
                "tools": ordered_tools,
                "capability_match_summary": match if match_event else None,
                "review": review,
            },
            "missing_steps": missing_steps,
            "ready_for_review": ready_for_review,
            "fit": fit,
            "recommendation": recommendation,
            "allowed_choices": allowed_choices,
            "review_state": review_state,
            "choice": choice,
        }

    def choice_allowed(self, turn_id: str, choice: str) -> bool:
        snapshot = self.snapshot(turn_id)
        return str(choice or "") in set(snapshot.get("allowed_choices") or [])

    @staticmethod
    def _latest_event(events: list[dict], event_type: str) -> dict | None:
        for event in reversed(events):
            if event.get("type") == event_type:
                return event
        return None

    @staticmethod
    def _latest_confirmed_match(events: list[dict], search_tool_call_id: str) -> dict | None:
        if not search_tool_call_id:
            return None
        for event in reversed(events):
            if event.get("type") != "capability_match_summary":
                continue
            payload = event.get("payload") or {}
            if str(payload.get("confirmed_after_tool_call_id") or "") == search_tool_call_id:
                return event
        return None

    def _active_explore_binding_event(self, events: list[dict]) -> dict | None:
        acquired = self._latest_event(events, "explore_binding_acquired")
        if acquired is None:
            return None
        binding_id = str((acquired.get("payload") or {}).get("browser_binding_id") or "")
        acquired_sequence = int(acquired.get("sequence") or 0)
        for event in events:
            if int(event.get("sequence") or 0) <= acquired_sequence:
                continue
            if event.get("type") not in {"explore_binding_released", "explore_binding_release_blocked"}:
                continue
            payload = event.get("payload") or {}
            if str(payload.get("browser_binding_id") or "") == binding_id:
                return None
        return acquired

    @staticmethod
    def _ordered_tools(tool_calls: list[dict], binding_event: dict | None) -> tuple[list[dict], list[str]]:
        binding = dict((binding_event or {}).get("payload") or {})
        binding_id = str(binding.get("browser_binding_id") or "")
        run_uid = str(binding.get("run_uid") or "")
        acquired_at = str((binding_event or {}).get("created_at") or "")
        completed = [
            call for call in tool_calls
            if str(call.get("status") or "") == "completed"
            and str(call.get("tool_name") or "") in REQUIRED_TOOL_ORDER
            and (not acquired_at or str(call.get("created_at") or "") >= acquired_at)
        ]
        position = 0
        evidence: list[dict] = []
        for call in completed:
            name = str(call.get("tool_name") or "")
            if name == "browser.observe":
                args = call.get("input") if isinstance(call.get("input"), dict) else {}
                matches_binding = (
                    bool(binding_id) and str(args.get("browser_binding_id") or "") == binding_id
                ) or (
                    bool(run_uid) and str(args.get("run_uid") or "") == run_uid
                )
                if not matches_binding:
                    continue
            if name == REQUIRED_TOOL_ORDER[position]:
                evidence.append({
                    "tool_call_id": str(call.get("tool_call_id") or ""),
                    "tool_name": name,
                    "sequence": int(call.get("sequence") or 0),
                })
                position += 1
                if position == len(REQUIRED_TOOL_ORDER):
                    break
        return evidence, list(REQUIRED_TOOL_ORDER[position:])
