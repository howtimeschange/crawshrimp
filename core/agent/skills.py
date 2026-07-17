from __future__ import annotations

SKILLS = {
    "general-agent-skill": {
        "skill_id": "general-agent-skill",
        "name": "general-agent-skill",
        "version": "2026-07-17",
        "procedure_steps": ["understand_goal", "inspect_workspace_or_tools", "execute_with_permission", "review_result"],
    },
    "web-onboarding-skill": {
        "skill_id": "web-onboarding-skill",
        "name": "web-onboarding-skill",
        "version": "2026-07-17",
        "procedure_steps": ["observe_page", "search_knowledge", "match_capability", "write_explore_review"],
    },
    "crawshrimp-adapter-skill": {
        "skill_id": "crawshrimp-adapter-skill",
        "name": "crawshrimp-adapter-skill",
        "version": "2026-07-17",
        "procedure_steps": ["draft_adapter", "validate_adapter", "install_with_approval"],
    },
    "web-automation-skill": {
        "skill_id": "web-automation-skill",
        "name": "web-automation-skill",
        "version": "2026-07-17",
        "procedure_steps": ["prefer_api_first", "use_dom_when_needed", "record_evidence"],
    },
    "data-analysis-skill": {
        "skill_id": "data-analysis-skill",
        "name": "data-analysis-skill",
        "version": "2026-07-17",
        "procedure_steps": ["find_output_ref", "preview_table", "summarize_with_evidence"],
    },
    "scheduled-data-crawl-skill": {
        "skill_id": "scheduled-data-crawl-skill",
        "name": "scheduled-data-crawl-skill",
        "version": "2026-07-17",
        "procedure_steps": ["verify_capability", "create_schedule", "check_heartbeat", "review_run"],
    },
}


def select_skills(goal: dict) -> list[dict]:
    domain = str((goal or {}).get("domain") or "")
    names = ["general-agent-skill"]
    if domain == "onboarding":
        names.extend(["web-onboarding-skill", "crawshrimp-adapter-skill", "web-automation-skill"])
    if domain in {"analysis", "export"}:
        names.append("data-analysis-skill")
    if domain in {"monitor", "schedule"}:
        names.append("scheduled-data-crawl-skill")
    return [SKILLS[name] for name in names if name in SKILLS]


def public_skill_selection(skill: dict, goal_id: str, plan_id: str) -> dict:
    return {
        "skill_id": str(skill.get("skill_id") or skill.get("name") or ""),
        "name": str(skill.get("name") or skill.get("skill_id") or ""),
        "version": str(skill.get("version") or ""),
        "goal_id": str(goal_id or ""),
        "plan_id": str(plan_id or ""),
        "procedure_steps": [str(item) for item in list(skill.get("procedure_steps") or [])[:20]],
    }
