"""
统一数据模型（UDM）与抽取结果。

坐标系（权威约定，前后端一致）：
- 单位：PDF 点（point），1/72 英寸。
- bbox 字段 x0, y0, x1, y1：原点在页面左上角，x 向右增大，y 向下增大（与 pdf.js 高亮一致）。
- Docling 路径：由 `ProvenanceItem.bbox.to_top_left_origin(page_height)` 再 `as_tuple()` 得到
  与页面 `size` 一致的左上角坐标系矩形。
- 前端使用 pdf.js 的 `PageViewport.convertToViewportRectangle([x0, y0, x1, y1])`
  将该矩形映射到 canvas/CSS 像素（与 `pdfjsLib` 渲染同一 viewport 时对齐）。
"""

from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field


class Bbox(BaseModel):
    x0: float
    y0: float
    x1: float
    y1: float


class DocumentChunk(BaseModel):
    chunk_id: str
    page_num: int = Field(..., description="1-based 页码")
    type: Literal["text", "table", "image"]
    content: str
    bbox: Bbox
    engine: str


class ExtractionField(BaseModel):
    value: str
    source_chunk_ids: List[str] = Field(default_factory=list)
    confidence: Literal["high", "medium", "low"]


class TenderInsightItem(BaseModel):
    """LLM 在固定字段以外自由归纳的条款、评分细则等（须带来源 chunk）。"""

    category: str = Field(..., max_length=120, description="条款类别标签，自拟或沿用常见类目")
    title: str = Field(..., max_length=240, description="本条要点短标题")
    summary: str = Field(
        ...,
        max_length=8000,
        description="可读归纳：要点、分项、阈值、程序等；不要输出 JSON/HTML",
    )
    source_chunk_ids: List[str] = Field(default_factory=list)
    confidence: Literal["high", "medium", "low"]


class NamedChecklistExtraction(BaseModel):
    """用户配置的「必查项」之一条抽取结果；field_key 与请求下发的清单一致。"""

    field_key: str = Field(..., max_length=80)
    value: str = ""
    source_chunk_ids: List[str] = Field(default_factory=list)
    confidence: Literal["high", "medium", "low"] = "low"


class TenderExtractionResult(BaseModel):
    """结构化清标字段 + 必查清单抽取 + 可变条款/细则归纳（discretionary_insights）。"""

    tender_name: Optional[ExtractionField] = None
    bidder_name: Optional[ExtractionField] = None
    budget_amount: Optional[ExtractionField] = None
    project_duration: Optional[ExtractionField] = None
    deposit_amount: Optional[ExtractionField] = None
    required_checklist_extractions: List[NamedChecklistExtraction] = Field(
        default_factory=list,
        description="与当次抽取下发的必查项 field_key 一一对应（尽量全覆盖）；未命中可 value 空",
    )
    #: 服务端在落库前写入本次选用的清标模型 slug（非 LLM 输出）。
    clearing_model: Optional[str] = Field(default=None, max_length=80)
    discretionary_insights: List[TenderInsightItem] = Field(
        default_factory=list,
        description="除上述固定项外，对废标条款、技术/商务评分细则等的补充抽取；无则空数组",
    )


class FieldOverride(BaseModel):
    """人工框选或修正后的字段覆盖。"""

    field_key: str
    value: str
    bbox: Bbox
    source_chunk_ids: List[str] = Field(default_factory=list)
    human_verified: bool = False


class PdfOutlineSection(BaseModel):
    """LLM 生成的目录项；必须通过 anchor_chunk_id 与 UDM 块对齐以实现 PDF 跳转。"""

    title: str = Field(..., max_length=400, description="目录显示标题（可略作归纳，勿空）")
    level: int = Field(2, ge=1, le=6, description="层级 1 最高；侧边栏可做缩进")
    anchor_chunk_id: str = Field(..., description="必须逐字匹配输入块表中的 chunk_id")


class StoredPdfOutline(BaseModel):
    """持久化快照：供 GET 文档与前端的 PDF 侧边目录。"""

    sections: List[PdfOutlineSection] = Field(default_factory=list)
    model: str | None = None
    generated_at: str | None = None


class PdfOutlineLLMPartial(BaseModel):
    """单次分窗的模型输出（仅 sections）；每窗建议不超过 45 条以免噪声。"""

    sections: List[PdfOutlineSection] = Field(
        default_factory=list,
        description="本章节目录；每项 anchor_chunk_id 须来自本分窗块表",
    )
