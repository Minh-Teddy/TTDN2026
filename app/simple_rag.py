from __future__ import annotations

import math
import os
import re
from collections import Counter

import httpx

WORD_PATTERN = re.compile(r"[\wÀ-ỹ]+", re.UNICODE)


def words(text: str) -> list[str]:
    return WORD_PATTERN.findall(text.lower())


def chunks(document: dict, size: int = 140, overlap: int = 30) -> list[dict]:
    tokens = document["content"].split()
    result = []
    for start in range(0, len(tokens), size - overlap):
        content = " ".join(tokens[start:start + size])
        if content:
            result.append({"title": document["title"], "content": content})
    return result


def similarity(query: str, text: str) -> float:
    query_counts, text_counts = Counter(words(query)), Counter(words(text))
    dot = sum(value * text_counts[word] for word, value in query_counts.items())
    query_norm = math.sqrt(sum(value * value for value in query_counts.values()))
    text_norm = math.sqrt(sum(value * value for value in text_counts.values()))
    return dot / (query_norm * text_norm) if query_norm and text_norm else 0.0


def retrieve(query: str, documents: list[dict], limit: int = 4) -> list[dict]:
    candidates = [chunk for document in documents for chunk in chunks(document)]
    ranked = sorted(candidates, key=lambda item: similarity(query, item["content"]), reverse=True)
    return ranked[:limit]


def extract_output_text(payload: dict) -> str:
    if payload.get("output_text"):
        return payload["output_text"]
    parts = []
    for item in payload.get("output", []):
        for content in item.get("content", []):
            if content.get("type") == "output_text":
                parts.append(content.get("text", ""))
    return "\n".join(parts).strip()


async def answer_question(question: str, documents: list[dict]) -> dict:
    sources = retrieve(question, documents)
    context = "\n\n".join(
        f"[Nguồn {index}: {source['title']}]\n{source['content']}"
        for index, source in enumerate(sources, 1)
    )
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return {
            "answer": "Chưa cấu hình OPENAI_API_KEY. Hệ thống đã tìm được các đoạn tài liệu liên quan bên dưới để bạn kiểm tra chế độ RAG.",
            "sources": sources,
            "demo_mode": True,
        }

    payload = {
        "model": os.getenv("OPENAI_MODEL", "gpt-5.6-luna"),
        "instructions": (
            "Bạn là trợ lý hỏi đáp RAG cho đồ án sinh viên. Chỉ trả lời dựa trên ngữ cảnh được cung cấp. "
            "Nếu ngữ cảnh không đủ, hãy nói rõ chưa tìm thấy thông tin. Trả lời ngắn gọn bằng tiếng Việt."
        ),
        "input": f"Ngữ cảnh:\n{context}\n\nCâu hỏi: {question}",
        "store": False,
    }
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(
                "https://api.openai.com/v1/responses",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json=payload,
            )
            response.raise_for_status()
        answer = extract_output_text(response.json())
        if not answer:
            raise ValueError("Mô hình không trả về nội dung.")
        return {"answer": answer, "sources": sources, "demo_mode": False}
    except (httpx.HTTPError, ValueError) as error:
        raise RuntimeError(f"Không thể gọi LLM: {error}") from error
