#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
【归档 / 非默认入口】招标文件智能拆分 — 冗余三卷法。
仓库根目录：pdf/、output/。
"""

import json
import sys
from pathlib import Path
from datetime import datetime

import fitz  # PyMuPDF

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
PDF_DIR = REPO_ROOT / "pdf"
OUTPUT_DIR = REPO_ROOT / "output"

PAGES_COMMON_HEADER = (7, 16)

VOLUMES = {
    "1-商务与风险卷": {
        "display": "卷A（商务与风险）",
        "description": "公共头 + 通用条款 + 工作细则 → 聚焦资格/合同/履约风险",
        "sections": [
            ("公共头部-专用条款", PAGES_COMMON_HEADER),
            ("通用条款", (29, 35)),
            ("开标评标定标工作细则", (35, 38)),
        ],
    },
    "2-评标打分卷": {
        "display": "卷B（评标打分）",
        "description": "公共头 + 要素与规则 + 评标规则 → 聚焦评标/打分标准",
        "sections": [
            ("公共头部-专用条款", PAGES_COMMON_HEADER),
            ("要素与规则（含评标规则）", (16, 27)),
        ],
    },
    "3-废标与格式卷": {
        "display": "卷C（废标与格式）",
        "description": "公共头 + 否决性条款 + 投标文件格式 → 聚焦废标项/格式要求",
        "sections": [
            ("公共头部-专用条款", PAGES_COMMON_HEADER),
            ("招标文件否决性条款摘要", (27, 29)),
            ("投标文件格式", (38, 43)),
        ],
    },
}


def validate_page_ranges(doc, volumes_config):
    total_pages = len(doc)
    print(f"\n📄 PDF 总页数: {total_pages}")
    errors = []
    for vol_name, vol_info in volumes_config.items():
        for section_name, (start, end) in vol_info["sections"]:
            if start < 1 or end > total_pages or start > end:
                errors.append(
                    f"  ❌ {vol_name}/{section_name}: 范围[{start}-{end}] 超出PDF范围[1-{total_pages}]"
                )
    return errors


def collect_pages(doc, sections):
    page_set = set()
    for section_name, (start, end) in sections:
        for p in range(start, end + 1):
            page_set.add(p)
    return sorted(page_set)


def extract_section_text(doc, sections, label=""):
    texts = []
    for section_name, (start, end) in sections:
        for p in range(start, end + 1):
            page = doc[p - 1]
            text = page.get_text().strip()
            if text:
                texts.append(f"  [{section_name}] 页{p}: {text[:80]}...")
    return texts


def split_pdf(pdf_path: str, output_dir: str = None):
    pdf_path = Path(pdf_path)
    if not pdf_path.exists():
        print(f"❌ 文件不存在: {pdf_path}")
        return False

    out_dir = Path(output_dir) if output_dir else pdf_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)

    doc = fitz.open(pdf_path)
    total_pages = len(doc)

    print("\n" + "=" * 60)
    print("  📐 招标文件智能拆分工具（归档）")
    print("=" * 60)
    print(f"  源文件:  {pdf_path.name}")
    print(f"  总页数:  {total_pages}")
    print(f"  输出:    {out_dir}")
    print("=" * 60)

    errors = validate_page_ranges(doc, VOLUMES)
    if errors:
        for e in errors:
            print(e)
        print("\n⚠️  页码范围超出，请调整 VOLUMES 配置")
        return False

    split_log = {
        "source_file": pdf_path.name,
        "total_pages": total_pages,
        "split_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "common_header": f"页{PAGES_COMMON_HEADER[0]}-{PAGES_COMMON_HEADER[1]}（专用条款）",
        "volumes": {},
    }

    for vol_name, vol_info in VOLUMES.items():
        pages = collect_pages(doc, vol_info["sections"])
        vol_filename = f"{vol_name}.pdf"
        vol_path = out_dir / vol_filename

        vol_doc = fitz.open()
        for p_num in pages:
            vol_doc.insert_pdf(doc, from_page=p_num - 1, to_page=p_num - 1)

        vol_doc.save(str(vol_path))
        vol_doc.close()

        preview_texts = extract_section_text(doc, vol_info["sections"])

        vol_record = {
            "display": vol_info["display"],
            "description": vol_info["description"],
            "sections": [
                {"section": s[0], "pages": f"页{s[1][0]}-{s[1][1]}"}
                for s in vol_info["sections"]
            ],
            "total_pages_used": len(pages),
            "unique_pages": sorted(set(pages)),
            "output_file": vol_filename,
            "file_size_KB": round(vol_path.stat().st_size / 1024, 1),
            "text_preview": preview_texts[:5],
        }
        split_log["volumes"][vol_name] = vol_record
        print(f"\n  ✅ 已生成: {vol_filename}")
        print(f"     包含页面: {page_list_summary(pages)}")
        print(f"     文件大小: {vol_record['file_size_KB']:.1f} KB")

    log_path = out_dir / "split_log.json"
    with open(log_path, "w", encoding="utf-8") as f:
        json.dump(split_log, f, ensure_ascii=False, indent=2)
    print(f"\n  📋 拆分日志: {log_path}")

    doc.close()
    print("\n" + "=" * 60)
    print("  ✅ 拆分完成！")
    print("=" * 60)

    return split_log


def page_list_summary(pages: list) -> str:
    if not pages:
        return ""
    ranges = []
    start = pages[0]
    end = pages[0]
    for p in pages[1:]:
        if p == end + 1:
            end = p
        else:
            ranges.append(f"{start}-{end}" if start != end else str(start))
            start = end = p
    ranges.append(f"{start}-{end}" if start != end else str(start))
    return f"第{', '.join(ranges)}页"


if __name__ == "__main__":
    pdf_files = list(PDF_DIR.glob("*招标文件*.pdf"))
    if not pdf_files:
        print("❌ 未找到招标文件PDF")
        sys.exit(1)

    split_pdf(str(pdf_files[0]), str(OUTPUT_DIR))
