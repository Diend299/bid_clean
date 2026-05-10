from __future__ import annotations

from typing import List, Optional, Tuple

import instructor
from litellm import completion

from app.config import settings
from app.llm.clearing_models import DEFAULT_CLEARING_MODEL_SLUG, resolve_clearing_litellm_model
from app.models.schemas import (
    DocumentChunk,
    ExtractionField,
    NamedChecklistExtraction,
    TenderExtractionResult,
    TenderInsightItem,
)

_MODE_MAP = {
    "json": instructor.Mode.JSON,
    "tools": instructor.Mode.TOOLS,
    "md_json": instructor.Mode.MD_JSON,
}


_instructor_client: object | None = None
_cached_instructor_mode: str | None = None


def _get_client():
    global _instructor_client, _cached_instructor_mode
    key = settings.instructor_mode
    if _instructor_client is not None and _cached_instructor_mode == key:
        return _instructor_client
    _cached_instructor_mode = key
    mode = _MODE_MAP.get(key, instructor.Mode.JSON)
    _instructor_client = instructor.from_litellm(completion, mode=mode)
    return _instructor_client

MAX_PROMPT_CHARS = 90_000
CONF_ORDER = {"high": 3, "medium": 2, "low": 1}


def _format_chunks_as_markdown(chunks: List[DocumentChunk]) -> str:
    """
    将 Chunk 拼装为「带隐藏 source_id 的标准 Markdown」喂给 LLM（见 plan2.md）。
    每个片段前一行：<!-- [source_id: {chunk_id}] -->
    """
    parts: List[str] = []
    for c in chunks:
        if not (c.content or "").strip():
            continue
        header = f"<!-- [source_id: {c.chunk_id}] -->"
        body = (c.content or "").strip()
        parts.append(f"{header}\n{body}")
    return "\n\n".join(parts)


def _chunk_prompt_chars(c: DocumentChunk) -> int:
    body = (c.content or "").strip()
    if not body:
        return 0
    return len(f"<!-- [source_id: {c.chunk_id}] -->\n") + len(body) + 4


def _window_chunks(chunks: List[DocumentChunk], max_chars: int) -> List[List[DocumentChunk]]:
    windows: List[List[DocumentChunk]] = []
    cur: List[DocumentChunk] = []
    size = 0
    for c in chunks:
        piece = _chunk_prompt_chars(c)
        if piece == 0:
            continue
        if cur and size + piece > max_chars:
            windows.append(cur)
            cur = []
            size = 0
        cur.append(c)
        size += piece
    if cur:
        windows.append(cur)
    return windows


def _merge_field(
    a: Optional[ExtractionField], b: Optional[ExtractionField]
) -> Optional[ExtractionField]:
    if a is None:
        return b
    if b is None:
        return a
    if CONF_ORDER.get(b.confidence, 0) > CONF_ORDER.get(a.confidence, 0):
        return b
    if CONF_ORDER.get(b.confidence, 0) < CONF_ORDER.get(a.confidence, 0):
        return a
    ids = list(dict.fromkeys(a.source_chunk_ids + b.source_chunk_ids))
    return ExtractionField(
        value=a.value if len(a.value) >= len(b.value) else b.value,
        source_chunk_ids=ids,
        confidence=a.confidence if CONF_ORDER[a.confidence] >= CONF_ORDER[b.confidence] else b.confidence,
    )


def _insight_key(it: TenderInsightItem) -> tuple[str, str]:
    return (it.category.strip().lower()[:120], it.title.strip().lower()[:240])


def _merge_insights(
    prev: List[TenderInsightItem], add: List[TenderInsightItem]
) -> List[TenderInsightItem]:
    m: dict[tuple[str, str], TenderInsightItem] = {}
    for it in prev + add:
        k = _insight_key(it)
        if not it.summary.strip():
            continue
        cur = m.get(k)
        if cur is None:
            m[k] = it
            continue
        if CONF_ORDER.get(it.confidence, 0) > CONF_ORDER.get(cur.confidence, 0):
            m[k] = it
        elif CONF_ORDER.get(it.confidence, 0) == CONF_ORDER.get(cur.confidence, 0):
            ids = list(dict.fromkeys(cur.source_chunk_ids + it.source_chunk_ids))
            longer = it if len(it.summary) > len(cur.summary) else cur
            m[k] = longer.model_copy(update={"source_chunk_ids": ids})
    return list(m.values())


_LEGACY_TOP_KEYS = frozenset(
    {"tender_name", "bidder_name", "budget_amount", "project_duration", "deposit_amount"}
)


def _merge_named_checklist(
    a: List[NamedChecklistExtraction], b: List[NamedChecklistExtraction]
) -> List[NamedChecklistExtraction]:
    m: dict[str, NamedChecklistExtraction] = {}
    for it in a + b:
        cur = m.get(it.field_key)
        if cur is None:
            m[it.field_key] = it
            continue
        if CONF_ORDER.get(it.confidence, 0) > CONF_ORDER.get(cur.confidence, 0):
            m[it.field_key] = it
        elif CONF_ORDER.get(it.confidence, 0) == CONF_ORDER.get(cur.confidence, 0):
            pick = it if len(it.value) > len(cur.value) else cur
            ids = list(dict.fromkeys(cur.source_chunk_ids + it.source_chunk_ids))
            m[it.field_key] = pick.model_copy(update={"source_chunk_ids": ids})
    return list(m.values())


def _order_checklist_by_defs(
    items: List[NamedChecklistExtraction], defs: List[Tuple[str, str]]
) -> List[NamedChecklistExtraction]:
    by_k = {x.field_key: x for x in items}
    out: List[NamedChecklistExtraction] = []
    seen: set[str] = set()
    for k, _ in defs:
        if k in by_k:
            out.append(by_k[k])
            seen.add(k)
    for x in items:
        if x.field_key not in seen:
            out.append(x)
            seen.add(x.field_key)
    return out


def _sync_legacy_from_checklist(r: TenderExtractionResult) -> TenderExtractionResult:
    by_k = {x.field_key: x for x in r.required_checklist_extractions}
    d = r.model_dump()
    for k in _LEGACY_TOP_KEYS:
        it = by_k.get(k)
        if it and (it.value or "").strip():
            d[k] = ExtractionField(
                value=it.value.strip(),
                source_chunk_ids=it.source_chunk_ids,
                confidence=it.confidence,
            ).model_dump()
    return TenderExtractionResult.model_validate(d)


def DEFAULT_REQUIRED_FIELD_DEFINITIONS() -> List[Tuple[str, str]]:
    return [
        ("tender_name", "招标项目名称"),
        ("bidder_name", "招标人姓名"),
        ("bidder_phone", "招标人联系方式"),
        ("budget_amount", "预算金额"),
        ("project_duration", "工期"),
        ("deposit_amount", "投标保证金"),
    ]


def _build_system_prompt(required_defs: List[Tuple[str, str]]) -> str:
    lines = "\n".join(f"- `{k}`：{lab}" for k, lab in required_defs)
    legacy_note = ", ".join(sorted(_LEGACY_TOP_KEYS))
    return (
        "你是「清标」用的招标文件抽取助手：除用户给出的**必查清单**外，还要主动归纳"
        "对投标有实质影响但不属于清单的条款（放入 discretionary_insights）。\n"
        "用户消息为 Markdown：每个片段前有一行注释 `<!-- [source_id: 某ID] -->`，其后为该片段正文（可含表格、列表）。\n\n"
        f"【必查清单】required_checklist_extractions：下列 field_key 必须**逐字**与之一致；每项尽量输出一条；"
        "能确定则 value 为非空简述，须带 source_chunk_ids（向上找最近的 `<!-- [source_id: xxx] -->`）；"
        "ID 严禁编造。\n"
        f"{lines}\n"
        "本窗口暂无对应内容时仍可输出该项，value 可为空字符串、confidence 偏低。\n\n"
        f"【与顶层兼容】以下顶层字段与同 field_key 的清单项必须一致（value、source_chunk_ids、confidence）：{legacy_note}。\n"
        "若某清单键不在上述集合，仅填入 required_checklist_extractions。\n\n"
        "confidence：high / medium / low。\n\n"
        "【自由归纳】discretionary_insights（数组，本窗口建议 0～15 条，宁少勿滥）：\n"
        "— 可能导致废标/否决投标；技术标/商务标评分细则；资格条件、评标办法、保证金等。\n"
        "— category、title、summary 可读归纳；每条须 source_chunk_ids；无则 [].\n"
        "**clearing_model** 必须输出为 null（由系统写入，切勿自填）。\n"
    )


def _merge_results(parts: List[TenderExtractionResult]) -> TenderExtractionResult:
    if not parts:
        return TenderExtractionResult()
    out = parts[0].model_copy(update={"clearing_model": None})
    for p in parts[1:]:
        merged_insights = _merge_insights(out.discretionary_insights, p.discretionary_insights)
        merged_check = _merge_named_checklist(
            out.required_checklist_extractions, p.required_checklist_extractions
        )
        out = TenderExtractionResult(
            tender_name=_merge_field(out.tender_name, p.tender_name),
            bidder_name=_merge_field(out.bidder_name, p.bidder_name),
            budget_amount=_merge_field(out.budget_amount, p.budget_amount),
            project_duration=_merge_field(out.project_duration, p.project_duration),
            deposit_amount=_merge_field(out.deposit_amount, p.deposit_amount),
            required_checklist_extractions=merged_check,
            discretionary_insights=merged_insights,
            clearing_model=None,
        )
    return out


def extract_tender_fields(
    chunks: List[DocumentChunk],
    *,
    clearing_model_slug: str = DEFAULT_CLEARING_MODEL_SLUG,
    required_defs: Optional[List[Tuple[str, str]]] = None,
) -> TenderExtractionResult:
    slug_clean = clearing_model_slug.strip().lower()

    def _stamp(r: TenderExtractionResult) -> TenderExtractionResult:
        return r.model_copy(update={"clearing_model": slug_clean})

    if not chunks:
        return _stamp(TenderExtractionResult())

    defs = (
        list(required_defs) if required_defs is not None else DEFAULT_REQUIRED_FIELD_DEFINITIONS()
    )
    if not defs:
        defs = DEFAULT_REQUIRED_FIELD_DEFINITIONS()

    windows = _window_chunks(chunks, MAX_PROMPT_CHARS)
    if not windows:
        return _stamp(TenderExtractionResult())
    partials: List[TenderExtractionResult] = []

    system = _build_system_prompt(defs)

    model = resolve_clearing_litellm_model(clearing_model_slug)

    for wi, win in enumerate(windows):
        user = (
            f"这是第 {wi + 1}/{len(windows)} 段文本块（同一招标文件的一部分）。\n\n"
            + _format_chunks_as_markdown(win)
        )
        client = _get_client()
        resp = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            response_model=TenderExtractionResult,
            api_key=settings.openai_api_key or None,
            api_base=settings.openai_api_base or None,
            max_retries=2,
        )
        partials.append(resp)

    merged = _merge_results(partials)
    ordered_check = _order_checklist_by_defs(merged.required_checklist_extractions, defs)
    merged = merged.model_copy(
        update={"required_checklist_extractions": ordered_check, "clearing_model": slug_clean}
    )
    return _sync_legacy_from_checklist(merged)
