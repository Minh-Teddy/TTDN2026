from __future__ import annotations

import os
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.deps import get_current_customer, get_db
from app.core.models import Bot, Customer, KnowledgeChunk, KnowledgeDocument
from app.core.native_rag import extract_file, index_document, retrieve
from app.shared_schemas import (
    HitTestIn, HitTestOut, HitTestRecord, KnowledgeContentOut, KnowledgeDocOut,
    KnowledgeQAIn, KnowledgeStatusIn, KnowledgeTextIn, KnowledgeUpdateTextIn,
)

router = APIRouter(prefix="/bots/{bot_id}/knowledge", tags=["knowledge"])
MAX_FILE_MB = 15
ALLOWED_EXT = {".pdf", ".docx", ".txt", ".md", ".markdown", ".csv", ".html", ".htm"}


async def _bot(session: AsyncSession, customer: Customer, bot_id: uuid.UUID) -> Bot:
    bot = await session.get(Bot, bot_id)
    if bot is None or bot.customer_id != customer.id:
        raise HTTPException(status_code=404, detail="Bot không tồn tại")
    return bot


async def _document(session: AsyncSession, bot: Bot, document_id: uuid.UUID) -> KnowledgeDocument:
    document = await session.get(KnowledgeDocument, document_id)
    if document is None or document.bot_id != bot.id:
        raise HTTPException(status_code=404, detail="Tài liệu không tồn tại")
    return document


async def _store(session: AsyncSession, bot: Bot, source_type: str, title: str, text: str, filename: str | None = None) -> KnowledgeDocument:
    document = KnowledgeDocument(bot_id=bot.id, source_type=source_type, title=title[:255], filename=filename, content=text, char_count=len(text), status="indexing")
    session.add(document)
    await session.flush()
    try:
        await index_document(session, document, text)
    except Exception as exc:
        await session.rollback()
        raise HTTPException(status_code=502, detail=f"Tạo embedding thất bại: {exc}") from exc
    await session.refresh(document)
    return document


@router.get("", response_model=list[KnowledgeDocOut])
async def list_documents(bot_id: uuid.UUID, customer: Customer = Depends(get_current_customer), session: AsyncSession = Depends(get_db)):
    bot = await _bot(session, customer, bot_id)
    return list((await session.execute(select(KnowledgeDocument).where(KnowledgeDocument.bot_id == bot.id).order_by(KnowledgeDocument.created_at.desc()))).scalars().all())


@router.post("/text", response_model=KnowledgeDocOut, status_code=status.HTTP_201_CREATED)
async def add_text(bot_id: uuid.UUID, body: KnowledgeTextIn, customer: Customer = Depends(get_current_customer), session: AsyncSession = Depends(get_db)):
    return await _store(session, await _bot(session, customer, bot_id), "text", body.title, body.text)


@router.post("/qa", response_model=KnowledgeDocOut, status_code=status.HTTP_201_CREATED)
async def add_qa(bot_id: uuid.UUID, body: KnowledgeQAIn, customer: Customer = Depends(get_current_customer), session: AsyncSession = Depends(get_db)):
    if not body.pairs:
        raise HTTPException(status_code=422, detail="Cần ít nhất một cặp hỏi đáp")
    text = "\n\n".join(f"Câu hỏi: {p.question}\nTrả lời: {p.answer}" for p in body.pairs)
    return await _store(session, await _bot(session, customer, bot_id), "qa", body.title or "Hỏi đáp", text)


@router.post("/file", response_model=KnowledgeDocOut, status_code=status.HTTP_201_CREATED)
async def add_file(bot_id: uuid.UUID, file: UploadFile = File(...), customer: Customer = Depends(get_current_customer), session: AsyncSession = Depends(get_db)):
    filename = file.filename or "document"
    if os.path.splitext(filename)[1].lower() not in ALLOWED_EXT:
        raise HTTPException(status_code=415, detail="Định dạng tệp chưa được hỗ trợ")
    raw = await file.read(MAX_FILE_MB * 1024 * 1024 + 1)
    if len(raw) > MAX_FILE_MB * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Tệp vượt quá 15 MB")
    return await _store(session, await _bot(session, customer, bot_id), "file", filename, extract_file(filename, raw), filename)


@router.delete("/{document_id}", status_code=204)
async def delete_document(bot_id: uuid.UUID, document_id: uuid.UUID, customer: Customer = Depends(get_current_customer), session: AsyncSession = Depends(get_db)):
    bot = await _bot(session, customer, bot_id)
    document = await _document(session, bot, document_id)
    await session.execute(delete(KnowledgeChunk).where(KnowledgeChunk.document_id == document.id))
    await session.delete(document)
    await session.commit()


@router.get("/{document_id}/content", response_model=KnowledgeContentOut)
async def get_document_content(bot_id: uuid.UUID, document_id: uuid.UUID, customer: Customer = Depends(get_current_customer), session: AsyncSession = Depends(get_db)):
    document = await _document(session, await _bot(session, customer, bot_id), document_id)
    return KnowledgeContentOut(source_type=document.source_type, editable=True, content=document.content or "", source="stored")


@router.put("/{document_id}/text", response_model=KnowledgeDocOut)
async def update_document_text(bot_id: uuid.UUID, document_id: uuid.UUID, body: KnowledgeUpdateTextIn, customer: Customer = Depends(get_current_customer), session: AsyncSession = Depends(get_db)):
    document = await _document(session, await _bot(session, customer, bot_id), document_id)
    if body.title:
        document.title = body.title
    document.status = "indexing"
    await index_document(session, document, body.text)
    await session.refresh(document)
    return document


@router.put("/{document_id}/file", response_model=KnowledgeDocOut)
async def replace_document_file(bot_id: uuid.UUID, document_id: uuid.UUID, file: UploadFile = File(...), customer: Customer = Depends(get_current_customer), session: AsyncSession = Depends(get_db)):
    document = await _document(session, await _bot(session, customer, bot_id), document_id)
    filename = file.filename or document.filename or "document"
    raw = await file.read(MAX_FILE_MB * 1024 * 1024 + 1)
    if len(raw) > MAX_FILE_MB * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Tệp vượt quá 15 MB")
    document.filename = filename
    document.title = filename
    await index_document(session, document, extract_file(filename, raw))
    await session.refresh(document)
    return document


@router.patch("/{document_id}/status", response_model=KnowledgeDocOut)
async def set_document_enabled(bot_id: uuid.UUID, document_id: uuid.UUID, body: KnowledgeStatusIn, customer: Customer = Depends(get_current_customer), session: AsyncSession = Depends(get_db)):
    document = await _document(session, await _bot(session, customer, bot_id), document_id)
    document.enabled = body.enabled
    await session.commit()
    await session.refresh(document)
    return document


@router.post("/hit-test", response_model=HitTestOut)
async def hit_test(bot_id: uuid.UUID, body: HitTestIn, customer: Customer = Depends(get_current_customer), session: AsyncSession = Depends(get_db)):
    bot = await _bot(session, customer, bot_id)
    rows = await retrieve(session, bot.id, body.query)
    return HitTestOut(records=[HitTestRecord(content=content, score=score) for content, score in rows])
