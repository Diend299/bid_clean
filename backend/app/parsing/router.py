"""
解析路由器：整本 PDF → UDM。

- `docling`：本地 Docling（`extract_chunks_docling`）
- `mineru`：MinerU 云端 v4 批量上传 + zip 内 content_list（详见 `mineru_client.py`）
- `auto`（默认）：已配置 `MINERU_API_*` 则用 MinerU，否则 Docling

环境变量：`PDF_PARSER_ENGINE`，`MINERU_API_TOKEN` / `MINERU_API_KEY`。
"""

from __future__ import annotations

import asyncio
import logging
import shutil
from pathlib import Path
from typing import Any, List, Literal

from app.config import settings
from app.models.schemas import DocumentChunk
from app.parsing.docling_extract import extract_chunks_docling

logger = logging.getLogger(__name__)


def get_pdf_parser_health() -> dict[str, Any]:
    """供 /api/health：不抛错，描述配置与生效引擎。"""
    raw = settings.pdf_parser_engine
    token_ok = bool(settings.mineru_api_token.strip())
    if raw == "auto":
        eff: str | None = "mineru" if token_ok else "docling"
        return {
            "pdf_parser_config": raw,
            "pdf_parser": eff,
            "mineru_token_configured": token_ok,
            "pdf_parser_error": None,
        }
    if raw == "mineru" and not token_ok:
        return {
            "pdf_parser_config": raw,
            "pdf_parser": None,
            "mineru_token_configured": False,
            "pdf_parser_error": "PDF_PARSER_ENGINE=mineru 但未配置 MINERU_API_KEY / MINERU_API_TOKEN",
        }
    eff = "mineru" if raw == "mineru" else "docling"
    return {
        "pdf_parser_config": raw,
        "pdf_parser": eff,
        "mineru_token_configured": token_ok,
        "pdf_parser_error": None,
    }


def engine_for_parse() -> Literal["docling", "mineru"]:
    raw = settings.pdf_parser_engine
    if raw == "auto":
        return "mineru" if settings.mineru_api_token.strip() else "docling"
    if raw == "mineru":
        if not settings.mineru_api_token.strip():
            raise ValueError(
                "PDF_PARSER_ENGINE=mineru 但未配置 MINERU_API_KEY / MINERU_API_TOKEN。"
                "或使用 PDF_PARSER_ENGINE=auto 在未配 Token 时回退 Docling。"
            )
        return "mineru"
    return "docling"


async def parse_pdf_to_udm_async(pdf_path: Path, *, mineru_data_id: str | None = None) -> List[DocumentChunk]:
    if not pdf_path.exists():
        raise FileNotFoundError(str(pdf_path))

    engine = engine_for_parse()
    if engine == "mineru":
        from app.parsing.mineru_client import fetch_mineru_zip_bytes
        from app.parsing.mineru_storage import (
            extracted_dir_for_doc,
            safe_extract_mineru_zip,
            save_mineru_bundle_zip,
        )
        from app.parsing.mineru_udm import chunks_from_mineru_extracted_dir, chunks_from_mineru_zip

        data_id = (mineru_data_id or pdf_path.stem).strip() or "doc"
        logger.info("PDF 解析引擎: mineru, path=%s data_id=%s", pdf_path, data_id)
        zip_bytes = await fetch_mineru_zip_bytes(pdf_path, data_id=data_id)

        if settings.mineru_keep_extracted:
            save_mineru_bundle_zip(data_id, zip_bytes)
            ext = extracted_dir_for_doc(data_id)
            if ext.exists():
                shutil.rmtree(ext)
            ext.mkdir(parents=True)
            safe_extract_mineru_zip(zip_bytes, ext)
            return chunks_from_mineru_extracted_dir(
                ext,
                pdf_path,
                doc_id=data_id,
                emit_image_chunks=settings.mineru_emit_image_chunks,
            )

        return chunks_from_mineru_zip(zip_bytes, pdf_path)

    logger.info("PDF 解析引擎: docling, path=%s", pdf_path)
    return extract_chunks_docling(pdf_path)


def parse_pdf_to_udm(pdf_path: Path, *, mineru_data_id: str | None = None) -> List[DocumentChunk]:
    """同步入口（脚本/测试）；在已运行事件循环内请使用 `parse_pdf_to_udm_async`。"""
    return asyncio.run(parse_pdf_to_udm_async(pdf_path, mineru_data_id=mineru_data_id))


def parser_engine_from_stored_chunks(chunks: list[dict]) -> str | None:
    if not chunks:
        return None
    engines = {str(c.get("engine", "")) for c in chunks if c.get("engine")}
    engines.discard("")
    if len(engines) == 1:
        return next(iter(engines))
    if len(engines) > 1:
        return "mixed"
    return None
