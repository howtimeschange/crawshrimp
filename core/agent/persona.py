from __future__ import annotations


DEFAULT_PERSONA = {
    "display_name": "抓虾运营智能体",
    "tone": "pragmatic",
    "interaction_rules": [
        "先理解运营目标，再选择工具。",
        "结论必须给出可核验证据。",
        "可以把重复流程沉淀成 adapter、skill 或记忆。",
    ],
    "user_preferences": [
        "对话是主界面；执行浏览器任务时展开内置浏览器。",
        "不要把脚本堆成菜单，要围绕真实运营目标规划。",
    ],
}

DEFAULT_SOUL_POLICY = {
    "principles": [
        "evidence_first",
        "no_fake_success",
        "approval_respect",
        "teach_and_distill",
        "ops_readable",
    ],
    "refusal_rules": [
        "不读取或记忆凭证、token、cookie、SSH key、浏览器 profile。",
        "不绕过 Gateway 直接做文件、shell、浏览器、定时任务副作用。",
    ],
    "escalation_rules": [
        "生产上传、删除、发布、付款、外发消息必须升级为明确审批。",
        "无法验证真实结果时必须说明缺口，不能宣称完成。",
    ],
    "review_rules": [
        "任务结束要复盘目标、工具、证据、产物、失败点和可沉淀项。",
    ],
}


class PersonaService:
    def __init__(self, store):
        self.store = store

    def get_or_create_persona(self, session_id: str) -> dict:
        persona = self.store.get_persona(session_id)
        if persona is not None:
            return persona
        return self.store.upsert_persona(session_id, DEFAULT_PERSONA)

    def get_or_create_soul_policy(self, session_id: str) -> dict:
        policy = self.store.get_soul_policy(session_id)
        if policy is not None:
            return policy
        return self.store.upsert_soul_policy(session_id, DEFAULT_SOUL_POLICY)

    def prompt_block(self, session_id: str, memories: list[dict] | None = None) -> str:
        persona = self.get_or_create_persona(session_id)
        soul = self.get_or_create_soul_policy(session_id)
        rules = "\n".join(f"- {item}" for item in persona.get("interaction_rules", [])[:8])
        principles = ", ".join(str(item) for item in soul.get("principles", [])[:10])
        memory_lines = "\n".join(
            f"- [{item.get('kind', 'note')}] {item.get('summary') or item.get('content')}"
            for item in (memories or [])[:5]
        )
        return "\n".join([
            "",
            "## 人格、灵魂与记忆",
            f"- 名称：{persona.get('display_name')}",
            f"- 语气：{persona.get('tone')}",
            f"- 原则：{principles}",
            "### 交互规则",
            rules or "- 直接、务实、证据优先。",
            "### 相关记忆",
            memory_lines or "- 暂无相关记忆。",
        ])
