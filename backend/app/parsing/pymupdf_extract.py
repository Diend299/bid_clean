from __future__ import annotations

from pathlib import Path
from typing import List

import fitz

from app.models.schemas import Bbox, DocumentChunk

# 文本过少视为扫描/图片页，走占位块
MIN_TEXT_CHARS = 30


def _text_from_block(block: dict) -> str:
    parts: List[str] = []
    for line in block.get("lines", []):
        for span in line.get("spans", []):
            t = span.get("text", "").strip()
            if t:
                parts.append(t)
    return "\n".join(parts).strip()


def extract_chunks_pymupdf(pdf_path: Path) -> List[DocumentChunk]:
    doc = fitz.open(pdf_path)
    chunks: List[DocumentChunk] = []
    try:
        for page_index in range(len(doc)):
            page = doc[page_index]
            page_num = page_index + 1
            raw_text = page.get_text().strip()
            page_rect = page.rect
            full_bbox = Bbox(
                x0=float(page_rect.x0),
                y0=float(page_rect.y0),
                x1=float(page_rect.x1),
                y1=float(page_rect.y1),
            )

            if len(raw_text) < MIN_TEXT_CHARS:
                chunks.append(
                    DocumentChunk(
                        chunk_id=f"page_{page_num}_block_0",
                        page_num=page_num,
                        type="image",
                        content="",
                        bbox=full_bbox,
                        engine="pymupdf_scanned_placeholder",
                    )
                )
                continue

            d = page.get_text("dict")
            block_idx = 0
            for block in d.get("blocks", []):
                btype = block.get("type", 0)
                bbox_raw = block.get("bbox")
                if not bbox_raw:
                    continue
                x0, y0, x1, y1 = bbox_raw
                bbox = Bbox(x0=float(x0), y0=float(y0), x1=float(x1), y1=float(y1))

                if btype == 0:
                    content = _text_from_block(block)
                    if not content:
                        continue
                    chunks.append(
                        DocumentChunk(
                            chunk_id=f"page_{page_num}_block_{block_idx}",
                            page_num=page_num,
                            type="text",
                            content=content,
                            bbox=bbox,
                            engine="pymupdf",
                        )
                    )
                    block_idx += 1
                elif btype == 1:
                    chunks.append(
                        DocumentChunk(
                            chunk_id=f"page_{page_num}_block_{block_idx}",
                            page_num=page_num,
                            type="image",
                            content="",
                            bbox=bbox,
                            engine="pymupdf_image",
                        )
                    )
                    block_idx += 1
    finally:
        doc.close()
    return chunks
