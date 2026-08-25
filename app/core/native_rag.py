from __future__ import annotations

import asyncio
import io
import re
import uuid
from dataclasses import dataclass
from functools import lru_cache

import httpx
from docx import Document as DocxDocument
from fastembed import TextEmbedding
from pypdf import PdfReader
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.models import Bot, KnowledgeChunk, KnowledgeDocument


@dataclass(slots=True)
class NativeChatResult:
    answer: str
    conversation_id: str
    message_id: str | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    total_price: float = 0.0
    usage_received: bool = False

    @property
    def dify_total_price(self) -> float:
        return self.total_price


@lru_cache(maxsize=1)
def _model() -> TextEmbedding:
    return TextEmbedding(model_name=settings.embedding_model)


async def embed(texts: list[str]) -> list[list[float]]:
    def run() -> list[list[float]]:
        return [v.tolist() for v in _model().embed(texts)]
    return await asyncio.to_thread(run)


def chunks(text: str) -> list[str]:
    clean = re.sub(r"\s+", " ", text).strip()
    if not clean:
        return []
    size, overlap = settings.rag_chunk_size, settings.rag_chunk_overlap
    return [clean[i:i + size] for i in range(0, len(clean), max(1, size - overlap))]


def extract_file(filename: str, raw: bytes) -> str:
    lower = filename.lower()
    if lower.endswith(".pdf"):
        return "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(raw)).pages)
    if lower.endswith(".docx"):
        return "\n".join(p.text for p in DocxDocument(io.BytesIO(raw)).paragraphs)
    if lower.endswith((".txt", ".md", ".markdown", ".csv", ".html", ".htm")):
        return raw.decode("utf-8", errors="replace")
    raise ValueError("RAG native hiện hỗ trợ PDF, DOCX, TXT, Markdown, CSV và HTML")


async def index_document(session: AsyncSession, doc: KnowledgeDocument, text: str) -> None:
    parts = chunks(text)
    if not parts:
        raise ValueError("Tài liệu không có nội dung văn bản")
    vectors = await embed(parts)
    await session.execute(delete(KnowledgeChunk).where(KnowledgeChunk.document_id == doc.id))
    for index, (content, vector) in enumerate(zip(parts, vectors)):
        session.add(KnowledgeChunk(bot_id=doc.bot_id, document_id=doc.id, chunk_index=index, content=content, embedding=vector))
    doc.content = text
    doc.char_count = len(text)
    doc.status = "completed"
    doc.error = None
    await session.commit()


async def retrieve(session: AsyncSession, bot_id: uuid.UUID, query: str) -> list[tuple[str, float]]:
    vector = (await embed([query]))[0]
    distance = KnowledgeChunk.embedding.cosine_distance(vector)
    rows = (await session.execute(
        select(KnowledgeChunk.content, distance.label("distance"))
        .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
        .where(KnowledgeChunk.bot_id == bot_id, KnowledgeDocument.enabled.is_(True))
        .order_by(distance).limit(settings.rag_top_k)
    )).all()
    return [(content, max(0.0, 1.0 - float(dist))) for content, dist in rows]


async def _generate(prompt: str) -> dict:
    async with httpx.AsyncClient(timeout=90) as client:
        if settings.llm_provider.lower() == "groq":
            if not settings.groq_api_key:
                raise RuntimeError("GROQ_API_KEY chưa được cấu hình")
            res = await client.post(
                f"{settings.groq_api_base.rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {settings.groq_api_key}"},
                json={"model": settings.groq_model, "messages": [{"role": "user", "content": prompt}], "temperature": 0.2},
            )
            res.raise_for_status()
            data = res.json()
            usage = data.get("usage") or {}
            return {"answer": data["choices"][0]["message"]["content"], "prompt_tokens": usage.get("prompt_tokens", 0), "completion_tokens": usage.get("completion_tokens", 0), "total_tokens": usage.get("total_tokens", 0)}
        if settings.llm_provider.lower() == "gemini":
            if not settings.gemini_api_key:
                raise RuntimeError("GEMINI_API_KEY chưa được cấu hình")
            res = await client.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{settings.gemini_model}:generateContent",
                headers={"x-goog-api-key": settings.gemini_api_key},
                json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.2}},
            )
            res.raise_for_status()
            data = res.json()
            usage = data.get("usageMetadata") or {}
            answer = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
            return {"answer": answer, "prompt_tokens": usage.get("promptTokenCount", 0), "completion_tokens": usage.get("candidatesTokenCount", 0), "total_tokens": usage.get("totalTokenCount", 0)}
    raise RuntimeError("LLM_PROVIDER phải là groq hoặc gemini")


async def generate_text(prompt: str) -> str:
    """Sinh văn bản bằng provider native đang chọn; dùng cho cả chat và KB phỏng vấn."""
    return (await _generate(prompt))["answer"]


async def answer(session: AsyncSession, bot: Bot, question: str) -> dict:
    found = await retrieve(session, bot.id, question)
    context = "\n\n".join(f"[Nguồn {i + 1}] {text}" for i, (text, _) in enumerate(found))
    shop = bot.shop_info or {}
    prompt = f"""Bạn là trợ lý của {bot.name}. Trả lời bằng tiếng Việt, giọng điệu {bot.tone or 'thân thiện'}.
Chỉ dùng thông tin trong NGỮ CẢNH. Nếu không đủ thông tin, nói rõ bạn chưa có dữ liệu; không bịa.
Thông tin cửa hàng: {shop}

NGỮ CẢNH:
{context or '(không tìm thấy tài liệu phù hợp)'}

CÂU HỎI: {question}
TRẢ LỜI:"""
    result = await _generate(prompt)
    result["sources"] = [{"content": text, "score": score} for text, score in found]
    result["conversation_id"] = str(uuid.uuid4())
    return result


async def chat(session: AsyncSession, bot: Bot, question: str) -> NativeChatResult:
    result = await answer(session, bot, question)
    return NativeChatResult(
        answer=result["answer"],
        conversation_id=result["conversation_id"],
        prompt_tokens=result.get("prompt_tokens", 0),
        completion_tokens=result.get("completion_tokens", 0),
        total_tokens=result.get("total_tokens", 0),
    )
