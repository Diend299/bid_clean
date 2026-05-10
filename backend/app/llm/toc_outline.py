"""使用 LLM（默认 DeepSeek Chat 等快模型）根据 UDM 块摘要生成 PDF 目录，并与 chunk_id 对齐。"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import List, Set

from app.config import settings
from app.models.schemas import DocumentChunk, PdfOutlineLLMPartial, PdfOutlineSection, StoredPdfOutline
from app.llm.extract import _get_client

logger = logging.getLogger(__name__)

MAX_WINDOW_CHARS = 52_000
MAX_SECTIONS_PER_WINDOW = 45


def _chunk_line_preview(c: DocumentChunk) -> str:
    one = " ".join((c.content or "").split())
    if len(one) > 380:
        one = one[:377] + "…"
    return f"{c.chunk_id}\tp{c.page_num}\t{one}"


def _window_chunks(chunks: List[DocumentChunk], budget: int) -> List[List[DocumentChunk]]:
    windows: List[List[DocumentChunk]] = []
    cur: List[DocumentChunk] = []
    size = 0
    for c in chunks:
        line_chars = len(_chunk_line_preview(c)) + 1
        if cur and size + line_chars > budget:
            windows.append(cur)
            cur = []
            size = 0
        cur.append(c)
        size += line_chars
    if cur:
        windows.append(cur)
    return windows


def generate_pdf_outline_llm(chunks: List[DocumentChunk]) -> StoredPdfOutline:
    if not chunks:
        return StoredPdfOutline(
            sections=[],
            model=settings.toc_llm_model,
            generated_at=datetime.now(timezone.utc).isoformat(),
        )

    nonempty = [c for c in chunks if (c.content or "").strip()]
    windows = _window_chunks(nonempty, MAX_WINDOW_CHARS) if nonempty else []
    if not windows:
        windows = [chunks] if chunks else []

    if not windows:
        return StoredPdfOutline(
            sections=[],
            model=settings.toc_llm_model,
            generated_at=datetime.now(timezone.utc).isoformat(),
        )

    model = settings.toc_llm_model
    if model and "/" not in model:
        model = f"openai/{model}"
    system = (
        "你是投标文件/招标文件阅读的「目录还原」助手。输入是多行块表：每行三列制表符分隔："
        "chunk_id、页码前缀 pN、该行对应块的文字摘要。\n\n"
        "任务：为这些块归纳出**层次分明、可读**的侧边目录条目，条目必须能跳到对应版面块。\n\n"
        "输出 JSON：`sections`，每项字段：\n"
        "- `title`：目录显示文字（可略压缩长标题，但必须保留辨析度；不得虚构文件主题）。\n"
        "- `level`：整数 1～6（1 为大章）；父子关系依文档顺序。\n"
        "- `anchor_chunk_id`：**必须严格逐字复制**输入中某一行的 chunk_id，禁止编造或使用未出现的 ID。\n\n"
        f"每条目应对应一个在文档中具有「章节/小节/条款」含义的位置；无关紧要碎片可跳过。"
        f"本分窗至多 {MAX_SECTIONS_PER_WINDOW} 条；宁缺毋滥。\n\n"
        "若本分窗几乎都是表格、图片说明或细碎噪声，可减少条目甚至返回空数组。"
    )

    merged: List[PdfOutlineLLMPartial] = []
    client = _get_client()

    for wi, win in enumerate(windows):
        body = "\n".join(_chunk_line_preview(c) for c in win)
        allowed: Set[str] = {c.chunk_id for c in win}
        user = (
            f"这是全文第 {wi + 1}/{len(windows)} 个分窗（按阅读顺序连续的块）。\n"
            f"本分窗可用的 chunk_id 集合大小为 {len(allowed)}。\n\n块表如下：\n{body}"
        )
        resp = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            response_model=PdfOutlineLLMPartial,
            api_key=settings.openai_api_key or None,
            api_base=settings.openai_api_base or None,
            max_retries=2,
        )
        merged.append(resp)
        logger.info("TOC LLM：分窗 %s/%s 得到 %s 条", wi + 1, len(windows), len(resp.sections))

    all_ids_ordered = [c.chunk_id for c in chunks]
    index_by_id = {cid: i for i, cid in enumerate(all_ids_ordered)}
    page_by_id = {c.chunk_id: c.page_num for c in chunks}

    seen: Set[str] = set()
    flat: List[PdfOutlineSection] = []
    if len(merged) != len(windows):
        logger.warning("TOC LLM：响应分窗数与输入不一致 %s/%s", len(merged), len(windows))

    for part, win in zip(merged, windows):
        win_ids = {c.chunk_id for c in win}
        for s in part.sections[:MAX_SECTIONS_PER_WINDOW]:
            if s.anchor_chunk_id not in win_ids:
                continue
            if s.anchor_chunk_id in seen:
                continue
            seen.add(s.anchor_chunk_id)
            flat.append(s)

    flat.sort(
        key=lambda s: (page_by_id.get(s.anchor_chunk_id, 9999), index_by_id.get(s.anchor_chunk_id, 999_999))
    )

    return StoredPdfOutline(
        sections=flat,
        model=settings.toc_llm_model,
        generated_at=datetime.now(timezone.utc).isoformat(),
    )
