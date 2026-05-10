#!/usr/bin/env python3
"""CLI：将整本 PDF 导出为 UDM JSON（chunk_id / bbox / engine）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_ROOT))

from app.parsing.router import parse_pdf_to_udm  # noqa: E402


def main() -> None:
    if len(sys.argv) < 2:
        print("用法: python scripts/export_udm.py <文件.pdf>", file=sys.stderr)
        sys.exit(1)
    path = Path(sys.argv[1])
    chunks = parse_pdf_to_udm(path)
    print(json.dumps([c.model_dump() for c in chunks], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
