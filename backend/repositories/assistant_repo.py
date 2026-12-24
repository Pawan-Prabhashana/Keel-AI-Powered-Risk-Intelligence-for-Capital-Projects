"""Repository for assistant conversations."""

import json
from typing import Any, Dict, List

from repositories._base import BaseRepo


class AssistantRepo(BaseRepo):
    def save(self, conversation_id: str, question: str, result: Dict[str, Any]) -> None:
        """Stores one completed exchange."""
        with self._cursor(commit=True) as cursor:
            cursor.execute(
                "INSERT INTO assistant_message (conversation_id, role, content) VALUES (?, ?, ?)",
                (conversation_id, "user", question))
            cursor.execute(
                "INSERT INTO assistant_message (conversation_id, role, content, tool_calls,"
                " grounding, model, input_tokens, output_tokens) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (conversation_id, "assistant", result["answer"], json.dumps(result["tools"]),
                 json.dumps(result["grounding"]), result["model"], result["input_tokens"],
                 result["output_tokens"]))

    def messages(self, conversation_id: str) -> List[Dict[str, Any]]:
        rows = self._fetch_all(
            "SELECT role, content, tool_calls, grounding, model, created_at"
            "  FROM assistant_message WHERE conversation_id = ? ORDER BY id", (conversation_id,))
        for row in rows:
            row["tool_calls"] = json.loads(row["tool_calls"])
            row["grounding"] = json.loads(row["grounding"]) if row["grounding"] else None
        return rows

    def conversations(self, limit: int = 30) -> List[Dict[str, Any]]:
        return self._fetch_all(
            """
            SELECT conversation_id AS id, MAX(created_at) AS updated_at,
                   COUNT(*) AS messages,
                   (SELECT content FROM assistant_message f
                     WHERE f.conversation_id = m.conversation_id ORDER BY id LIMIT 1) AS title
              FROM assistant_message m GROUP BY conversation_id
             ORDER BY MAX(id) DESC LIMIT ?
            """, (limit,))
