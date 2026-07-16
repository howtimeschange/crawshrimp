from __future__ import annotations

SKILLS = {
    "general-agent-skill": {
        "name": "general-agent-skill",
        "version": "2026-07-17",
        "procedure_steps": ["understand_goal", "inspect_workspace_or_tools", "execute_with_permission", "review_result"],
    },
    "web-onboarding-skill": {
        "name": "web-onboarding-skill",
        "version": "2026-07-17",
        "procedure_steps": ["observe_page", "search_knowledge", "match_capability", "write_explore_review"],
    },
    "crawshrimp-adapter-skill": {
        "name": "crawshrimp-adapter-skill",
        "version": "2026-07-17",
        "procedure_steps": ["draft_adapter", "validate_adapter", "install_with_approval"],
    },
    "web-automation-skill": {
        "name": "web-automation-skill",
        "version": "2026-07-17",
        "procedure_steps": ["prefer_api_first", "use_dom_when_needed", "record_evidence"],
    },
    "data-analysis-skill": {
        "name": "data-analysis-skill",
        "version": "2026-07-17",
        "procedure_steps": ["find_output_ref", "preview_table", "summarize_with_evidence"],
    },
    "scheduled-data-crawl-skill": {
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
