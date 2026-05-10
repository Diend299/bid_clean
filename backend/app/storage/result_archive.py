"""将 SQLite 中文档快照写入「留档文件夹」，便于离线查看或与 MinerU 产物同级浏览。"""

from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path
from typing import Any

from app.parsing.router import parser_engine_from_stored_chunks

from .paths import document_archive_dir

logger = logging.getLogger(__name__)


def sync_document_archive(doc_id: str) -> None:
    """从 SQLite 同步 meta.json / chunks.json / extraction.json / overrides.json。"""
    from app.storage.store import get_store

    rec = get_store().get(doc_id)
    if not rec:
        logger.warning("sync_document_archive: 文档不存在 %s", doc_id)
        return
    root = document_archive_dir(doc_id)
    root.mkdir(parents=True, exist_ok=True)

    pdf_path_r = Path(rec.pdf_path).resolve()
    arch_pdf = root / "document.pdf"
    if pdf_path_r.is_file():
        try:
            need = not arch_pdf.exists() or pdf_path_r.stat().st_size != arch_pdf.stat().st_size
            if need:
                shutil.copyfile(pdf_path_r, arch_pdf)
        except OSError as e:
            logger.warning("留档复制 PDF 失败 %s → %s: %s", pdf_path_r, arch_pdf, e)

    engine = parser_engine_from_stored_chunks(rec.chunks)
    meta: dict[str, Any] = {
        "id": rec.id,
        "original_name": rec.original_name,
        "created_at": rec.created_at,
        "pdf_path_in_archive": "document.pdf",
        "pdf_path_active": str(rec.pdf_path),
        "chunk_count": len(rec.chunks),
        "parser_engine": engine,
    }
    (root / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    (root / "chunks.json").write_text(
        json.dumps(rec.chunks, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    if rec.extraction is not None:
        (root / "extraction.json").write_text(
            json.dumps(rec.extraction, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    else:
        p = root / "extraction.json"
        if p.exists():
            p.unlink()
    (root / "overrides.json").write_text(
        json.dumps(rec.overrides, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (root / "README.txt").write_text(
        "本目录为解析留档：document.pdf、meta.json、chunks.json；"
        "MinerU 结果在 mineru/（bundle.zip、extracted/）。\n",
        encoding="utf-8",
    )
