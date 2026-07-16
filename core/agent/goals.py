from __future__ import annotations


def classify_goal(text: str) -> dict:
    raw = str(text or "").strip()
    lowered = raw.lower()
    if "自动导出" in raw or ("export" in lowered and "page" in lowered):
        return {
            "domain": "onboarding",
            "user_text": raw,
            "target_objects": ["page", "table"],
            "desired_outcome": "solidify_export_capability",
            "success_criteria": ["observe_page", "search_existing_capability", "produce_explore_review"],
        }
    if any(word in raw for word in ["测试", "修复", "文件", "脚本"]) or any(word in lowered for word in ["test", "fix", "file", "shell"]):
        return {
            "domain": "workspace",
            "user_text": raw,
            "target_objects": ["workspace"],
            "desired_outcome": "autonomous_workspace_task",
            "success_criteria": ["plan", "use_workspace_tools", "show_diff_or_shell_result"],
        }
    return {
        "domain": "general",
        "user_text": raw,
        "target_objects": [],
        "desired_outcome": "answer_or_plan",
        "success_criteria": ["respond_with_evidence"],
    }
