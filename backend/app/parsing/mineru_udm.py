"""
将 MinerU zip 包内的 content_list（0–1000 归一化 bbox）转为 UDM DocumentChunk。

坐标换算：按本地 PDF 各页 MediaBox 宽高将 0–1000 线性映射到 PDF point，
与 `schemas.py`（左上原点、y 向下）及前端 pdf.js 约定一致。
"""

from __future__ import annotations

import io
from collections import defaultdict
import json
import logging
import re
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pymupdf as fitz

from app.models.schemas import Bbox, DocumentChunk
from app.parsing.docling_extract import _normalize_checkboxes

logger = logging.getLogger(__name__)

# image / chart 单独处理（可选生成 image 块）；其余版式类仍跳过
_ALWAYS_SKIP_TYPES = frozenset(
    {
        "seal",
        "header",
        "footer",
        "page_number",
        "aside_text",
        "page_footnote",
        "page_header",
        "page_footer",
        "page_aside_text",
    }
)
_IMAGE_TYPES = frozenset({"image", "chart"})

_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _quick_strip_html(html: str) -> str:
    """表格 HTML 压成可读纯文本，避免把整段 HTML 塞进 LLM。"""
    t = html.replace("<br>", "\n").replace("<br/>", "\n").replace("<br />", "\n")
    t = _HTML_TAG_RE.sub(" ", t)
    return _normalize_checkboxes("\n".join(line.strip() for line in t.splitlines() if line.strip()))


def _norm1000_to_pdf_bbox(b: list[Any], page_w: float, page_h: float) -> Bbox:
    x0, y0, x1, y1 = (float(b[0]), float(b[1]), float(b[2]), float(b[3]))
    return Bbox(
        x0=x0 / 1000.0 * page_w,
        y0=y0 / 1000.0 * page_h,
        x1=x1 / 1000.0 * page_w,
        y1=y1 / 1000.0 * page_h,
    )


def _v2_text_spans(nodes: Any) -> str:
    if not isinstance(nodes, list):
        return ""
    parts: list[str] = []
    for n in nodes:
        if isinstance(n, dict) and n.get("type") == "text":
            parts.append(str(n.get("content", "")))
    return _normalize_checkboxes("\n".join(parts).strip())


def _v2_text_from_list_item(entry: Any) -> str:
    """content_list v2 的 list_items 元素多为 dict（item_type + item_content），禁止 str(dict) 展示给用户。"""
    if isinstance(entry, str):
        return _normalize_checkboxes(entry.strip())
    if not isinstance(entry, dict):
        return ""
    ic = entry.get("item_content")
    if isinstance(ic, list):
        t = _v2_text_spans(ic)
        if t:
            return t
    if entry.get("type") == "text" and isinstance(entry.get("content"), str):
        return _normalize_checkboxes(str(entry["content"]).strip())
    nested = entry.get("list_items") or entry.get("items")
    if isinstance(nested, list):
        inner = [_v2_text_from_list_item(x) for x in nested]
        return _normalize_checkboxes("\n".join(s for s in inner if s.strip()))
    return ""


def _v2_list_plain_text(content: dict[str, Any]) -> str:
    items = content.get("list_items") or content.get("items")
    if not isinstance(items, list):
        return ""
    lines: list[str] = []
    for it in items:
        line = _v2_text_from_list_item(it)
        if line.strip():
            lines.append(line.strip())
    return _normalize_checkboxes("\n".join(lines))


def _v2_fallback_plain(content: dict[str, Any]) -> str:
    """未知 v2 块结构时尽量抽出正文，避免整段 json.dumps 进 UDM。"""
    skip_keys = frozenset({"item_type", "list_type", "type", "level"})

    def walk(o: Any, out: list[str]) -> None:
        if isinstance(o, dict):
            c = o.get("content")
            if isinstance(c, str) and c.strip():
                out.append(c.strip())
            for k, v in o.items():
                if k == "content":
                    continue
                if k in skip_keys:
                    continue
                if isinstance(v, (dict, list)):
                    walk(v, out)
                elif isinstance(v, str) and v.strip():
                    # 仅当你在 MinerU 里确知为正文时才保留零散字符串（避免抓到 id / 枚举值）
                    if k in ("text", "code_body", "code_content"):
                        out.append(v.strip())
        elif isinstance(o, list):
            for x in o:
                walk(x, out)

    acc: list[str] = []
    walk(content, acc)
    return _normalize_checkboxes("\n".join(dict.fromkeys(acc)))


def _content_from_v2_item(it: dict[str, Any]) -> tuple[str, str]:
    """返回 (document_chunk_type, text_content)。"""
    t = it.get("type") or ""
    content = it.get("content")
    if not isinstance(content, dict):
        return "text", ""

    if t == "title":
        body = _v2_text_spans(content.get("title_content"))
        level = content.get("level")
        if level and body:
            body = f"{'#' * int(level)} {body}"
        return "text", body
    if t == "paragraph":
        return "text", _v2_text_spans(content.get("paragraph_content"))
    if t in ("equation", "equation_interline"):
        mc = content.get("math_content")
        if isinstance(mc, list):
            return "text", _normalize_checkboxes("\n".join(str(x) for x in mc))
        return "text", _normalize_checkboxes(str(content.get("text", "") or mc or ""))
    if t == "table":
        html = (
            content.get("table_body")
            or content.get("html")
            or content.get("table_html")
            or ""
        )
        if isinstance(html, str) and html.strip():
            return "table", _quick_strip_html(html)
        cap = content.get("table_caption")
        if isinstance(cap, list) and cap:
            return "table", "\n".join(str(x) for x in cap)
        return "table", ""
    if t == "list":
        body = _v2_list_plain_text(content)
        return ("text", body) if body else ("text", "")
    if t == "code":
        cb = content.get("code_body") or content.get("code_content") or ""
        caps = content.get("code_caption") or []
        cap_s = "\n".join(str(x) for x in caps) if isinstance(caps, list) else ""
        body = _normalize_checkboxes(str(cb))
        return "text", (cap_s + "\n" + body).strip() if cap_s else body

    # 兜底：深摘正文，杜绝把 item_type/item_content 等结构整段给用户看
    fallback = _v2_fallback_plain(content)
    if fallback.strip():
        return "text", fallback
    try:
        return "text", _normalize_checkboxes(json.dumps(content, ensure_ascii=False)[:8000])
    except Exception:
        return "text", ""


def _content_from_v1_item(item: dict[str, Any]) -> tuple[str, str]:
    t = item.get("type") or ""
    if t == "text":
        return "text", _normalize_checkboxes(str(item.get("text") or ""))
    if t == "table":
        html = str(item.get("table_body") or "")
        caps = item.get("table_caption") or []
        foot = item.get("table_footnote") or []
        cap_s = ""
        if isinstance(caps, list) and caps:
            cap_s = "\n".join(str(x) for x in caps) + "\n"
        body = _quick_strip_html(html) if html.strip() else ""
        foot_s = ""
        if isinstance(foot, list) and foot:
            foot_s = "\n" + "\n".join(str(x) for x in foot)
        return "table", (cap_s + body + foot_s).strip()
    if t == "list":
        items = item.get("list_items") or []
        if isinstance(items, list):
            return "text", "\n".join(_normalize_checkboxes(str(x)) for x in items if str(x).strip())
        return "text", ""
    if t == "equation":
        return "text", _normalize_checkboxes(str(item.get("text") or ""))
    if t == "code":
        caps = item.get("code_caption") or []
        cap_s = "\n".join(str(x) for x in caps) if isinstance(caps, list) else ""
        body = _normalize_checkboxes(str(item.get("code_body") or ""))
        return "text", (cap_s + "\n" + body).strip() if cap_s else body

    tx = item.get("text")
    if isinstance(tx, str) and tx.strip():
        return "text", _normalize_checkboxes(tx)

    return "text", ""


def _flatten_v2(raw: list[Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for page_idx, page_items in enumerate(raw):
        if not isinstance(page_items, list):
            continue
        for it in page_items:
            if isinstance(it, dict):
                row = dict(it)
                row["page_idx"] = page_idx
                out.append(row)
    return out


def _pick_zip_member_for_content_list(
    names: list[str], *, prefer_v2: bool = False
) -> tuple[str, str] | None:
    names_sorted = sorted(names)
    v1 = [n for n in names_sorted if n.endswith("content_list.json") and "v2" not in n.lower()]
    v2 = [n for n in names_sorted if "content_list_v2.json" in n]
    if prefer_v2:
        if v2:
            return v2[0], "v2"
        if v1:
            return v1[0], "v1"
    else:
        if v1:
            return v1[0], "v1"
        if v2:
            return v2[0], "v2"
    return None


def _items_from_raw_payload(raw_data: Any, version: str) -> list[dict[str, Any]]:
    if version == "v2":
        if not isinstance(raw_data, list):
            raise RuntimeError("MinerU content_list_v2 根须为数组")
        logger.info("MinerU: 使用 content_list v2")
        return _flatten_v2(raw_data)
    if isinstance(raw_data, list):
        logger.info("MinerU: 使用 content_list v1")
        return raw_data
    raise RuntimeError("MinerU content_list v1 根须为数组")


def _load_items_from_zip(zip_bytes: bytes) -> tuple[list[dict[str, Any]], str]:
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        names = z.namelist()
        picked = _pick_zip_member_for_content_list(names, prefer_v2=False)
        if not picked:
            raise RuntimeError(
                "MinerU zip 中未找到 content_list.json / content_list_v2.json。"
                "若 API 调整了包结构，请检查 zip 内文件列表: " + repr(sorted(names)[:30])
            )
        member, ver = picked
        logger.info("MinerU zip: 读取 %s", member)
        raw_data = json.loads(z.read(member))
        return _items_from_raw_payload(raw_data, ver), ver


def _discover_content_list_file(root: Path, *, prefer_v2: bool = False) -> tuple[Path, str]:
    v1: list[Path] = []
    v2: list[Path] = []
    for p in root.rglob("*.json"):
        nl = p.name.lower()
        if "content_list_v2" in nl:
            v2.append(p)
        elif nl.endswith("content_list.json") and "v2" not in nl:
            v1.append(p)
    v1.sort(key=lambda x: str(x))
    v2.sort(key=lambda x: str(x))
    if prefer_v2:
        if v2:
            return v2[0], "v2"
        if v1:
            return v1[0], "v1"
    else:
        if v1:
            return v1[0], "v1"
        if v2:
            return v2[0], "v2"
    raise RuntimeError(f"MinerU 解压目录中未找到 content_list JSON: {root}")


def _load_items_from_dir(
    extracted_root: Path, *, prefer_v2: bool = False
) -> tuple[list[dict[str, Any]], str]:
    path, ver = _discover_content_list_file(extracted_root, prefer_v2=prefer_v2)
    logger.info("MinerU 解压目录: 使用 %s (%s)", path, ver)
    raw_data = json.loads(path.read_text(encoding="utf-8"))
    return _items_from_raw_payload(raw_data, ver), ver


def _rel_image_path_for_item(item: dict[str, Any], version: str) -> str | None:
    if version == "v1":
        p = item.get("img_path") or ""
        p = str(p).strip().replace("\\", "/")
        return p or None
    content = item.get("content")
    if isinstance(content, dict):
        src = content.get("image_source")
        if isinstance(src, dict):
            p = src.get("path") or ""
            p = str(p).strip().replace("\\", "/")
            return p or None
    return None


def _image_alt_text(item: dict[str, Any], version: str) -> str:
    if version == "v1":
        return str(item.get("content") or "").strip() or "image"
    content = item.get("content")
    if isinstance(content, dict):
        return str(content.get("content") or "").strip() or "image"
    return "image"


def _markdown_image_line(alt: str, api_prefix: str, rel_posix: str) -> str:
    """对路径分段做 quote，避免空格等破坏 Markdown / URL。"""
    safe = "/".join(quote(seg, safe="") for seg in rel_posix.split("/") if seg)
    return f"![{alt}]({api_prefix.rstrip('/')}/{safe})"


def _build_chunks_from_items(
    items: list[dict[str, Any]],
    version: str,
    pdf_path: Path,
    *,
    emit_image_chunks: bool,
    image_api_prefix: str | None,
) -> list[DocumentChunk]:
    doc = fitz.open(pdf_path)
    try:
        page_sizes: list[tuple[float, float]] = []
        for i in range(doc.page_count):
            r = doc[i].rect
            page_sizes.append((float(r.width), float(r.height)))
    finally:
        doc.close()

    chunks: list[DocumentChunk] = []
    layout_idx = 0

    for item in items:
        if not isinstance(item, dict):
            continue
        t = item.get("type") or ""

        if t in _ALWAYS_SKIP_TYPES:
            continue

        if t in _IMAGE_TYPES:
            if not (emit_image_chunks and image_api_prefix):
                continue
            rel = _rel_image_path_for_item(item, version)
            if not rel:
                continue
        else:
            rel = None

        pidx = int(item.get("page_idx", 0))
        if pidx < 0 or pidx >= len(page_sizes):
            logger.warning("MinerU: 跳过非法 page_idx=%s", pidx)
            continue
        pw, ph = page_sizes[pidx]
        page_num = pidx + 1

        bbox_raw = item.get("bbox")
        if not isinstance(bbox_raw, list) or len(bbox_raw) < 4:
            continue

        try:
            bbox = _norm1000_to_pdf_bbox(bbox_raw, pw, ph)
        except Exception:
            continue

        if t in _IMAGE_TYPES and rel and image_api_prefix:
            alt = _image_alt_text(item, version)
            text = _markdown_image_line(alt, image_api_prefix, rel)
            ctype: Any = "image"
        else:
            if version == "v2":
                d_type, text = _content_from_v2_item(item)
            else:
                d_type, text = _content_from_v1_item(item)

            if d_type == "table":
                ctype = "table"
            else:
                ctype = "text"

            if not (text or "").strip():
                continue

        temp_id = f"__sort_{layout_idx}__"
        layout_idx += 1
        chunks.append(
            DocumentChunk(
                chunk_id=temp_id,
                page_num=page_num,
                type=ctype,
                content=text.strip(),
                bbox=bbox,
                engine="mineru",
            )
        )

    chunks.sort(key=lambda c: (c.page_num, c.bbox.y0, c.bbox.x0, c.chunk_id))
    per_page: dict[int, int] = defaultdict(int)
    out: list[DocumentChunk] = []
    for c in chunks:
        per_page[c.page_num] += 1
        new_id = f"page_{c.page_num}_block_{per_page[c.page_num]}"
        out.append(c.model_copy(update={"chunk_id": new_id}))
    logger.info("MinerU UDM: 生成 %s 个 chunk", len(out))
    return out


def chunks_from_mineru_zip(zip_bytes: bytes, pdf_path: Path) -> list[DocumentChunk]:
    items, version = _load_items_from_zip(zip_bytes)
    return _build_chunks_from_items(
        items,
        version,
        pdf_path,
        emit_image_chunks=False,
        image_api_prefix=None,
    )


def chunks_from_mineru_extracted_dir(
    extracted_root: Path,
    pdf_path: Path,
    *,
    doc_id: str,
    emit_image_chunks: bool,
) -> list[DocumentChunk]:
    items, version = _load_items_from_dir(extracted_root, prefer_v2=emit_image_chunks)
    prefix = f"/api/documents/{doc_id}/mineru-assets" if emit_image_chunks else None
    return _build_chunks_from_items(
        items,
        version,
        pdf_path,
        emit_image_chunks=bool(emit_image_chunks and prefix),
        image_api_prefix=prefix,
    )
