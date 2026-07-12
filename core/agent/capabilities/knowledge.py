from __future__ import annotations

from core.knowledge_service import search_knowledge


class KnowledgeCapabilities:
    def __init__(self, searcher=None):
        self.searcher = searcher or search_knowledge

    def search(self, query: str = "", adapter_id: str = "", task_id: str = "", url: str = "", limit: int = 8) -> dict:
        return dict(
            self.searcher(
                str(query or ""),
                adapter_id=str(adapter_id or ""),
                task_id=str(task_id or ""),
                url=str(url or ""),
                limit=max(1, min(int(limit or 8), 20)),
            )
        )
