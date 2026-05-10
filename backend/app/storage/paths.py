"""解析结果留档路径：data/<results_subdir>/<doc_id>/ 。"""

from __future__ import annotations

from pathlib import Path

from app.config import settings


def document_archive_dir(doc_id: str) -> Path:
    """每个 PDF 一档：含 document.pdf、meta.json、chunks.json；MinerU 在 mineru/。"""
    return (settings.data_dir / settings.results_subdir / doc_id).resolve()
