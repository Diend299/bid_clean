#!/usr/bin/env python3
"""调用 MinerU v4 批量上传 API，将 zip 归档列表与 content_list 片段写入 output/mineru_sample。

用法（在仓库根目录）:
  python backend/scripts/test_mineru_one_pdf.py "D:\\path\\to\\file.pdf"

依赖 .env 中的 MINERU_API_TOKEN / MINERU_API_KEY 等（由 app.config 加载）。
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import sys
import zipfile
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent
sys.path.insert(0, str(BACKEND_ROOT))

from app.parsing.mineru_client import fetch_mineru_zip_bytes  # noqa: E402
from app.parsing.mineru_udm import chunks_from_mineru_zip  # noqa: E402


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "pdf",
        type=Path,
        default=REPO_ROOT / "pdf" / "中山大学珠海校区体育场馆改造工程项目施工图设计-招标文件.pdf",
        nargs="?",
        help="待解析 PDF 路径",
    )
    ap.add_argument(
        "--data-id",
        default="test_sysu_pdf",
        help="传给 MinerU 的 data_id",
    )
    args = ap.parse_args()
    pdf_path: Path = args.pdf
    out_dir = REPO_ROOT / "output" / "mineru_sample"
    out_dir.mkdir(parents=True, exist_ok=True)

    if not pdf_path.is_file():
        print(f"错误: 找不到文件 {pdf_path}", file=sys.stderr)
        sys.exit(1)

    print(f"PDF: {pdf_path} ({pdf_path.stat().st_size} bytes)")
    print("正在请求 MinerU（可能需数分钟）…")

    zip_bytes = await fetch_mineru_zip_bytes(pdf_path, data_id=args.data_id)
    zip_path = out_dir / "result.zip"
    zip_path.write_bytes(zip_bytes)
    print(f"已保存 zip: {zip_path} ({len(zip_bytes)} bytes)")

    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        names = sorted(z.namelist())
        (out_dir / "_zip_member_list.txt").write_text("\n".join(names), encoding="utf-8")
        print(f"zip 内文件数: {len(names)}")

        v1 = [n for n in names if n.endswith("content_list.json") and "v2" not in n.lower()]
        v2 = [n for n in names if "content_list_v2.json" in n]
        pick = v1[0] if v1 else (v2[0] if v2 else None)
        if pick:
            raw = json.loads(z.read(pick))
            if isinstance(raw, list) and raw and isinstance(raw[0], list):
                sample_path = out_dir / "sample_content_list_v2_head.json"
                sample_path.write_text(
                    json.dumps(raw[:2], ensure_ascii=False, indent=2), encoding="utf-8"
                )
                print(f"已写入 v2 前两页片段: {sample_path} (源: {pick})")
            elif isinstance(raw, list):
                sample = raw[:8] if len(raw) > 8 else raw
                sample_path = out_dir / "sample_content_list_head.json"
                sample_path.write_text(
                    json.dumps(sample, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                print(f"已写入 content_list 前几条: {sample_path} (源: {pick})")
        else:
            print("警告: zip 中未找到 content_list/json", file=sys.stderr)

    chunks = chunks_from_mineru_zip(zip_bytes, pdf_path)
    summary = {
        "chunk_count": len(chunks),
        "first_3": [c.model_dump() for c in chunks[:3]],
    }
    summary_path = out_dir / "udm_summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"UDM chunk 数: {len(chunks)}，摘要: {summary_path}")


if __name__ == "__main__":
    asyncio.run(main())
