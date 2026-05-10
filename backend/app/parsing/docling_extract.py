"""
使用 Docling 版面引擎将整本 PDF 转为 UDM（DocumentChunk）。
表格通过 TableItem.export_to_markdown(doc) 转为 Markdown 写入 content。
"""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path
from typing import Any, List

from app.models.schemas import Bbox, DocumentChunk

_CHECKBOX_REPLACEMENTS: list[tuple[str, str]] = [
    ("☑", "[X]"),
    ("✓", "[X]"),
    ("✔", "[X]"),
    ("√", "[X]"),
    ("(√)", "[X]"),
    ("[√]", "[X]"),
    ("☐", "[ ]"),
    ("( )", "[ ]"),
]


def _normalize_checkboxes(text: str) -> str:
    t = text
    for a, b in _CHECKBOX_REPLACEMENTS:
        t = t.replace(a, b)
    t = re.sub(r"\(\s*\)", "[ ]", t)
    return t


def _page_number_1based(prov_page_no: int, doc: Any) -> int:
    """将 Docling provenance.page_no 映射为 1-based 与前端/pdf.js 一致。"""
    if not doc.pages:
        return max(1, prov_page_no)
    keys = sorted(doc.pages.keys())
    if not keys:
        return max(1, prov_page_no)
    # 多数 PDF：page_no 与 pages 键同为 1..N
    if keys[0] == 1:
        return prov_page_no
    return prov_page_no + 1


def _bbox_for_item(doc: Any, prov: Any) -> Bbox | None:
    page = doc.pages.get(prov.page_no)
    if page is None or page.size is None:
        return None
    _pw, page_h = page.size.as_tuple()
    tl = prov.bbox.to_top_left_origin(page_height=page_h)
    tup = tl.as_tuple()
    if len(tup) != 4:
        return None
    x0, y0, x1, y1 = (float(tup[0]), float(tup[1]), float(tup[2]), float(tup[3]))
    return Bbox(
        x0=min(x0, x1),
        y0=min(y0, y1),
        x1=max(x0, x1),
        y1=max(y0, y1),
    )


def extract_chunks_docling(pdf_path: Path) -> List[DocumentChunk]:
    try:
        from docling.document_converter import DocumentConverter
        from docling_core.types.doc import DoclingDocument, PictureItem, TableItem, TextItem
    except ImportError as e:  # pragma: no cover
        raise RuntimeError(
            "未安装 docling，请在后端环境执行: pip install docling"
        ) from e

    converter = DocumentConverter()
    result = converter.convert(str(pdf_path))
    doc: DoclingDocument = result.document

    chunks: List[DocumentChunk] = []
    layout_idx = 0

    for item, _level in doc.iterate_items(with_groups=False, traverse_pictures=False):
        if isinstance(item, PictureItem):
            continue

        if not getattr(item, "prov", None):
            continue

        prov0 = item.prov[0]
        page_num = _page_number_1based(prov0.page_no, doc)
        bbox = _bbox_for_item(doc, prov0)
        if bbox is None:
            continue

        chunk_type: str
        content: str

        if isinstance(item, TableItem):
            chunk_type = "table"
            content = item.export_to_markdown(doc).strip()
            if not content:
                continue
        elif isinstance(item, TextItem):
            chunk_type = "text"
            raw = (item.text or "").strip()
            if not raw:
                continue
            content = _normalize_checkboxes(raw)
        else:
            continue

        temp_id = f"__sort_{layout_idx}__"
        layout_idx += 1

        chunks.append(
            DocumentChunk(
                chunk_id=temp_id,
                page_num=page_num,
                type=chunk_type,  # type: ignore[arg-type]
                content=content,
                bbox=bbox,
                engine="docling",
            )
        )

    chunks.sort(key=lambda c: (c.page_num, c.bbox.y0, c.bbox.x0, c.chunk_id))
    per_page: dict[int, int] = defaultdict(int)
    out: List[DocumentChunk] = []
    for c in chunks:
        per_page[c.page_num] += 1
        new_id = f"page_{c.page_num}_block_{per_page[c.page_num]}"
        out.append(c.model_copy(update={"chunk_id": new_id}))
    return out
