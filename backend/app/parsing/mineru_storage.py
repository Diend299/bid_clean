"""MinerU 结果 zip 落盘与安全解压（防 zip-slip）。"""

from __future__ import annotations

import io
import logging
import zipfile
from pathlib import Path, PurePosixPath

logger = logging.getLogger(__name__)


def mineru_extractions_root(doc_id: str) -> Path:
    """MinerU 落盘：`data/result/<doc_id>/mineru/`（与留档并列）。"""
    from app.storage.paths import document_archive_dir

    return (document_archive_dir(doc_id) / "mineru").resolve()


def mineru_extractions_legacy_dir(doc_id: str) -> Path:
    """历史路径：仅用于读取仍未迁移的旧解压目录。"""
    from app.config import settings

    return (settings.data_dir / settings.mineru_extractions_subdir / doc_id).resolve()


def save_mineru_bundle_zip(doc_id: str, zip_bytes: bytes) -> Path:
    root = mineru_extractions_root(doc_id)
    root.mkdir(parents=True, exist_ok=True)
    bundle = root / "bundle.zip"
    bundle.write_bytes(zip_bytes)
    logger.info("MinerU: 已保存 zip %s (%s bytes)", bundle, len(zip_bytes))
    return bundle


def safe_extract_mineru_zip(zip_bytes: bytes | Path, dest_dir: Path) -> None:
    """解压 zip 至 dest_dir。拒绝含 `..`、绝对路径或逃出目标目录的成员。"""
    dest_dir = dest_dir.resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)

    def _open_zf() -> zipfile.ZipFile:
        if isinstance(zip_bytes, Path):
            return zipfile.ZipFile(zip_bytes, "r")
        return zipfile.ZipFile(io.BytesIO(zip_bytes), "r")

    with _open_zf() as zf:
        bad: list[str] = []
        for info in zf.infolist():
            name_raw = info.filename.replace("\\", "/")
            if not name_raw or name_raw.endswith("/"):
                continue
            pp = PurePosixPath(name_raw)
            if pp.is_absolute():
                bad.append(info.filename)
                continue
            if ".." in pp.parts:
                bad.append(info.filename)
                continue
            out = dest_dir.joinpath(*pp.parts).resolve()
            try:
                out.relative_to(dest_dir)
            except ValueError:
                bad.append(info.filename)

        if bad:
            raise RuntimeError(f"MinerU zip 包含非法路径项（已拒绝）: {bad[:15]}")

        zf.extractall(dest_dir)

    logger.info("MinerU: 解压完成 → %s", dest_dir)


def extracted_dir_for_doc(doc_id: str) -> Path:
    preferred = mineru_extractions_root(doc_id) / "extracted"
    if preferred.is_dir():
        return preferred
    legacy = mineru_extractions_legacy_dir(doc_id) / "extracted"
    if legacy.is_dir():
        return legacy
    return preferred
