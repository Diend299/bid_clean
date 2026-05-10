from __future__ import annotations

import logging
import mimetypes
import shutil
import uuid
from pathlib import Path, PurePosixPath
from typing import Any, Optional

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.config import settings
from app.models.schemas import Bbox, DocumentChunk, FieldOverride, TenderExtractionResult
from app.parsing.router import (
    get_pdf_parser_health,
    parse_pdf_to_udm_async,
    parser_engine_from_stored_chunks,
)
from app.hitl.bbox_resolve import resolve_text_from_bbox
from app.llm.clearing_models import DEFAULT_CLEARING_MODEL_SLUG, resolve_clearing_litellm_model
from app.llm.extract import DEFAULT_REQUIRED_FIELD_DEFINITIONS, extract_tender_fields
from app.storage.store import get_store

app = FastAPI(title="AI 清标 API", version="0.1.0")
_log = logging.getLogger("uvicorn.error")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def _startup() -> None:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    (settings.data_dir / "uploads").mkdir(parents=True, exist_ok=True)
    (settings.data_dir / settings.results_subdir).mkdir(parents=True, exist_ok=True)
    get_store()
    h = get_pdf_parser_health()
    _log.info(
        "PDF 解析 配置=%s 生效=%s mineru_token=%s 错误=%s",
        h.get("pdf_parser_config"),
        h.get("pdf_parser"),
        h.get("mineru_token_configured"),
        h.get("pdf_parser_error"),
    )


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"status": "ok", **get_pdf_parser_health()}


@app.post("/api/documents/upload")
async def upload_document(file: UploadFile = File(...)) -> dict[str, Any]:
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "仅支持 PDF 上传")

    store = get_store()
    doc_id = str(uuid.uuid4())
    from app.storage.paths import document_archive_dir

    arch_root = document_archive_dir(doc_id)
    arch_root.mkdir(parents=True, exist_ok=True)
    dest = arch_root / "document.pdf"

    with dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)

    try:
        chunks = await parse_pdf_to_udm_async(dest, mineru_data_id=doc_id)
    except ValueError as e:
        shutil.rmtree(arch_root, ignore_errors=True)
        raise HTTPException(400, str(e)) from e
    except TimeoutError as e:
        shutil.rmtree(arch_root, ignore_errors=True)
        raise HTTPException(504, str(e)) from e
    except RuntimeError as e:
        shutil.rmtree(arch_root, ignore_errors=True)
        raise HTTPException(502, str(e)) from e
    store.create_document(file.filename, dest, chunks, doc_id=doc_id)

    parser_engine = chunks[0].engine if chunks else None
    return {
        "id": doc_id,
        "original_name": file.filename,
        "chunk_count": len(chunks),
        "parser_engine": parser_engine,
        "archive_dir_relative": str(Path(settings.results_subdir) / doc_id),
    }


@app.get("/api/documents")
def list_documents(limit: int = 200) -> dict[str, Any]:
    """历史记录：SQLite 条目 + 磁盘留档路径 `data/{results_subdir}/<doc_id>/`。"""
    items = get_store().list_summaries(limit=max(1, min(limit, 500)))
    return {
        "items": items,
        "results_subdir": settings.results_subdir,
    }


@app.get("/api/documents/{doc_id}")
def get_document(doc_id: str) -> dict[str, Any]:
    rec = get_store().get(doc_id)
    if not rec:
        raise HTTPException(404, "文档不存在")
    from app.storage.paths import document_archive_dir
    from app.storage.result_archive import sync_document_archive

    if not (document_archive_dir(doc_id) / "meta.json").exists():
        sync_document_archive(doc_id)
    layout_chunks = [
        {
            "chunk_id": c["chunk_id"],
            "type": c.get("type", "text"),
            "markdown": c.get("content", ""),
            "bbox": c["bbox"],
            "page_num": c["page_num"],
        }
        for c in rec.chunks
    ]
    eng = parser_engine_from_stored_chunks(rec.chunks)
    return {
        "id": rec.id,
        "original_name": rec.original_name,
        "chunks": rec.chunks,
        "layout_chunks": layout_chunks,
        "parser_engine": eng,
        "extraction": rec.extraction,
        "overrides": rec.overrides,
    }


@app.get("/api/documents/{doc_id}/pdf")
def get_document_pdf(doc_id: str):
    rec = get_store().get(doc_id)
    if not rec:
        raise HTTPException(404, "文档不存在")
    path = Path(rec.pdf_path)
    if not path.exists():
        raise HTTPException(404, "PDF 文件缺失")
    return FileResponse(path, media_type="application/pdf", filename=rec.original_name)


@app.get("/api/documents/{doc_id}/mineru-assets/{resource_path:path}")
def get_mineru_asset(doc_id: str, resource_path: str):
    """提供 MinerU 解压目录内的图片等资源（仅 MinerU 解析的文档）。"""
    rec = get_store().get(doc_id)
    if not rec:
        raise HTTPException(404, "文档不存在")
    if parser_engine_from_stored_chunks(rec.chunks) != "mineru":
        raise HTTPException(404, "该文档无 MinerU 资源")
    from app.parsing.mineru_storage import extracted_dir_for_doc

    root = extracted_dir_for_doc(doc_id).resolve()
    if not root.is_dir():
        raise HTTPException(404, "MinerU 解压目录不存在")

    rel = PurePosixPath(resource_path.strip())
    if not str(resource_path).strip() or rel.is_absolute() or ".." in rel.parts:
        raise HTTPException(400, "非法资源路径")

    target = (root / rel).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        raise HTTPException(400, "资源路径越界") from None
    if not target.is_file():
        raise HTTPException(404, "资源文件不存在")

    media, _enc = mimetypes.guess_type(str(target))
    return FileResponse(target, media_type=media or "application/octet-stream")


class ExtractResponse(BaseModel):
    extraction: TenderExtractionResult


class RequiredFieldDefinition(BaseModel):
    field_key: str = Field(..., min_length=1, max_length=80, pattern=r"^[a-z][a-z0-9_]{0,62}$")
    label_zh: str = Field(..., min_length=1, max_length=240)


class ExtractRequestBody(BaseModel):
    """清标抽取：可选指定模型与用户维护的必查项清单。"""

    clearing_model: str | None = Field(
        default=None,
        description="清标模型 slug：deepseek-v4-flash | deepseek-v4-pro",
    )
    required_fields: list[RequiredFieldDefinition] | None = None


@app.get("/api/extract-options")
def extract_options() -> dict[str, Any]:
    from app.llm.clearing_models import public_clearing_models

    return {
        "default_clearing_model": DEFAULT_CLEARING_MODEL_SLUG,
        "clearing_models": public_clearing_models(),
    }


@app.post("/api/documents/{doc_id}/extract")
def run_extract(doc_id: str, body: ExtractRequestBody | None = None) -> ExtractResponse:
    rec = get_store().get(doc_id)
    if not rec:
        raise HTTPException(404, "文档不存在")
    chunks = [DocumentChunk.model_validate(c) for c in rec.chunks]
    if not settings.openai_api_key:
        raise HTTPException(503, "未配置 API 密钥（OPENAI_API_KEY 或 BID_ASSEMBLER_DEEPSEEK_API_KEY）")

    b = body or ExtractRequestBody()
    slug_raw = (b.clearing_model or "").strip().lower()
    slug = slug_raw if slug_raw else DEFAULT_CLEARING_MODEL_SLUG
    try:
        resolve_clearing_litellm_model(slug)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e

    defs_pairs: list[tuple[str, str]]
    if b.required_fields:
        seen: set[str] = set()
        defs_pairs = []
        for rf in b.required_fields:
            if rf.field_key in seen:
                raise HTTPException(400, f"重复 field_key：{rf.field_key}")
            seen.add(rf.field_key)
            defs_pairs.append((rf.field_key, rf.label_zh))
    else:
        defs_pairs = DEFAULT_REQUIRED_FIELD_DEFINITIONS()

    result = extract_tender_fields(
        chunks, clearing_model_slug=slug, required_defs=defs_pairs
    )
    get_store().set_extraction(doc_id, result)
    return ExtractResponse(extraction=result)


class ResolveBboxBody(BaseModel):
    page_num: int
    bbox: Bbox


class FieldPatchBody(BaseModel):
    field_key: str
    page_num: int
    bbox: Bbox
    value: str = ""
    source_chunk_ids: list[str] = []
    human_verified: bool = True


@app.post("/api/documents/{doc_id}/resolve-bbox")
def resolve_bbox(doc_id: str, body: ResolveBboxBody) -> dict[str, Any]:
    """根据 bbox 与页码从已解析 chunk 聚合文本。"""
    rec = get_store().get(doc_id)
    if not rec:
        raise HTTPException(404, "文档不存在")
    chunks = [DocumentChunk.model_validate(c) for c in rec.chunks]
    text, ids = resolve_text_from_bbox(chunks, body.page_num, body.bbox)
    return {"text": text, "source_chunk_ids": ids}


@app.patch("/api/documents/{doc_id}/fields")
def patch_field(doc_id: str, body: FieldPatchBody) -> dict[str, Any]:
    rec = get_store().get(doc_id)
    if not rec:
        raise HTTPException(404, "文档不存在")
    chunks = [DocumentChunk.model_validate(c) for c in rec.chunks]
    value = body.value.strip()
    source_ids = list(body.source_chunk_ids)
    if not value:
        value, source_ids = resolve_text_from_bbox(chunks, body.page_num, body.bbox)
    override = FieldOverride(
        field_key=body.field_key,
        value=value,
        bbox=body.bbox,
        source_chunk_ids=source_ids,
        human_verified=body.human_verified,
    )
    out = get_store().append_override(doc_id, override)
    return {"overrides": [o.model_dump() for o in out]}


@app.get("/api/demo/highlight-fixture")
def demo_highlight_fixture() -> dict[str, Any]:
    """供前端在无上传时校验高亮坐标（与 schemas 坐标系一致）。"""
    return {
        "chunks": [
            {
                "chunk_id": "page_1_block_1",
                "page_num": 1,
                "type": "text",
                "content": "示例块",
                "bbox": {"x0": 72, "y0": 120, "x1": 400, "y1": 150},
                "engine": "fixture",
            }
        ]
    }
