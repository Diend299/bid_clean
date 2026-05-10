"""可选：用 pdfplumber 抽取表格为 table 类型 chunk（与 PyMuPDF 文本块并存）。"""

from __future__ import annotations

from pathlib import Path
from typing import List

import pdfplumber

from app.models.schemas import Bbox, DocumentChunk


def _table_to_markdown(rows: list) -> str:
    if not rows:
        return ""
    lines: List[str] = []
    for row in rows:
        cells = [str(c or "").replace("|", "\\|").strip() for c in row]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def extract_table_chunks(pdf_path: Path) -> List[DocumentChunk]:
    out: List[DocumentChunk] = []
    with pdfplumber.open(pdf_path) as pdf:
        for page_index, page in enumerate(pdf.pages):
            page_num = page_index + 1
            try:
                tables = page.find_tables() or []
            except Exception:
                continue
            for ti, table in enumerate(tables):
                try:
                    bbox = table.bbox
                    if not bbox:
                        continue
                    x0, y0, x1, y1 = bbox
                    md = _table_to_markdown(table.extract() or [])
                    if not md:
                        continue
                    out.append(
                        DocumentChunk(
                            chunk_id=f"page_{page_num}_table_{ti}",
                            page_num=page_num,
                            type="table",
                            content=md,
                            bbox=Bbox(x0=float(x0), y0=float(y0), x1=float(x1), y1=float(y1)),
                            engine="pdfplumber",
                        )
                    )
                except Exception:
                    continue
    return out
