from __future__ import annotations

import re


def _target_platforms(raw: str, lowered: str) -> list[str]:
    """Return stable capability-platform identifiers explicitly named by the user."""
    aliases = {
        "temu": (r"\btemu\b", "特木"),
    }
    return [
        platform
        for platform, patterns in aliases.items()
        if any(re.search(pattern, lowered, re.IGNORECASE) for pattern in patterns)
    ]


def _target_topics(raw: str) -> list[str]:
    if "商品流量" not in raw:
        return []
    return ["goods_traffic_detail" if "详情" in raw else "goods_traffic_list"]


def classify_goal(text: str) -> dict:
    raw = str(text or "").strip()
    lowered = raw.lower()
    target_platforms = _target_platforms(raw, lowered)
    target_topics = _target_topics(raw)
    recurring = (
        any(word in raw for word in ["以后每天", "每天", "每日", "每周", "定时"])
        or any(word in lowered for word in ["daily", "weekly", "schedule"])
    )
    export_like = any(word in raw for word in ["导出", "自动导出"]) or "export" in lowered
    if recurring and export_like:
        schedule = {"frequency": "daily", "time_of_day": ""}
        if "每周" in raw or "weekly" in lowered:
            schedule["frequency"] = "weekly"
            weekday_map = {
                "一": 1,
                "二": 2,
                "三": 3,
                "四": 4,
                "五": 5,
                "六": 6,
                "日": 7,
                "天": 7,
            }
            for label, day in weekday_map.items():
                if f"每周{label}" in raw or f"周{label}" in raw:
                    schedule["weekday"] = day
                    break
        return {
            "domain": "schedule",
            "user_text": raw,
            "target_objects": ["page", "table"],
            "desired_outcome": "schedule_recurring_export",
            "success_criteria": ["match_stable_capability", "preview_schedule", "approve_schedule", "persist_schedule"],
            "schedule": schedule,
        }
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
        "target_platforms": target_platforms,
        "target_topics": target_topics,
        "target_objects": [],
        "desired_outcome": "answer_or_plan",
        "success_criteria": ["respond_with_evidence"],
    }
