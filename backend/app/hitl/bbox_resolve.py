"""根据 PDF 坐标与页码，从 UDM chunk 中聚合重叠文本（人工框选后回填）。"""

from __future__ import annotations

from typing import List, Tuple

from app.models.schemas import Bbox, DocumentChunk


def _intersects(a: Bbox, b: Bbox) -> bool:
    return not (a.x1 < b.x0 or b.x1 < a.x0 or a.y1 < b.y0 or b.y1 < a.y0)


def resolve_text_from_bbox(
    chunks: List[DocumentChunk], page_num: int, bbox: Bbox
) -> Tuple[str, List[str]]:
    target = bbox
    hits: List[DocumentChunk] = []
    for c in chunks:
        if c.page_num != page_num:
            continue
        if not c.content.strip():
            continue
        if _intersects(c.bbox, target):
            hits.append(c)
    hits.sort(key=lambda x: (x.bbox.y0, x.bbox.x0))
    ids = [h.chunk_id for h in hits]
    text = "\n".join(h.content.strip() for h in hits if h.content.strip())
    return text, ids
