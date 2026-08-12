from __future__ import annotations

import uuid

from app.core.native_rag import NativeChatResult, generate_text


class NativeLLMClient:
    """Small provider-native adapter used by channel and utility flows."""

    async def chat(
        self,
        *,
        user_message: str,
        user_id: str,
        inputs: dict | None = None,
        conversation_id: str | None = None,
        api_key: str | None = None,
    ) -> NativeChatResult:
        context = ""
        if inputs:
            context = f"\nCấu hình nghiệp vụ: {inputs}"
        answer = await generate_text(f"{context}\nCâu hỏi của người dùng: {user_message}")
        return NativeChatResult(answer=answer, conversation_id=conversation_id or str(uuid.uuid4()))

    async def aclose(self) -> None:
        return None


native_llm_client = NativeLLMClient()
