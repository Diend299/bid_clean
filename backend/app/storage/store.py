from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from app.config import settings
from app.models.schemas import DocumentChunk, FieldOverride, TenderExtractionResult
from app.parsing.router import parser_engine_from_stored_chunks


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class DocumentRecord:
    id: str
    original_name: str
    pdf_path: str
    chunks: list[dict]
    extraction: Optional[dict]
    overrides: list[dict]
    created_at: str | None = None
    outline: Optional[dict[str, Any]] = None


class DocumentStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._conn() as c:
            c.execute(
                """
                CREATE TABLE IF NOT EXISTS documents (
                    id TEXT PRIMARY KEY,
                    original_name TEXT,
                    pdf_path TEXT,
                    chunks_json TEXT,
                    extraction_json TEXT,
                    overrides_json TEXT,
                    created_at TEXT
                )
                """
            )
            cols = {row[1] for row in c.execute("PRAGMA table_info(documents)").fetchall()}
            if "outline_json" not in cols:
                c.execute("ALTER TABLE documents ADD COLUMN outline_json TEXT")

    def create_document(
        self,
        original_name: str,
        pdf_path: Path,
        chunks: list[DocumentChunk],
        doc_id: str | None = None,
    ) -> str:
        new_id = doc_id or str(uuid.uuid4())
        with self._conn() as c:
            c.execute(
                """
                INSERT INTO documents (id, original_name, pdf_path, chunks_json, extraction_json, overrides_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_id,
                    original_name,
                    str(pdf_path),
                    json.dumps([c.model_dump() for c in chunks], ensure_ascii=False),
                    None,
                    json.dumps([], ensure_ascii=False),
                    _utc_now(),
                ),
            )
        from app.storage.result_archive import sync_document_archive

        sync_document_archive(new_id)
        return new_id

    def list_summaries(self, limit: int = 200) -> list[dict[str, Any]]:
        """供历史列表 API：不传完整 chunks_json 以外字段时需轻量计数。"""
        with self._conn() as c:
            rows = c.execute(
                """
                SELECT id, original_name, created_at, chunks_json
                FROM documents
                ORDER BY datetime(created_at) DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            try:
                ch = json.loads(row["chunks_json"])
                chunks = ch if isinstance(ch, list) else []
                n = len(chunks)
                eng = parser_engine_from_stored_chunks(chunks)
            except Exception:
                n, eng = 0, None
            out.append(
                {
                    "id": row["id"],
                    "original_name": row["original_name"] or "",
                    "created_at": row["created_at"] or "",
                    "chunk_count": n,
                    "parser_engine": eng,
                }
            )
        return out

    def get(self, doc_id: str) -> Optional[DocumentRecord]:
        with self._conn() as c:
            row = c.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if not row:
            return None
        extraction = json.loads(row["extraction_json"]) if row["extraction_json"] else None
        outline_raw = row["outline_json"] if "outline_json" in row.keys() else None
        outline = json.loads(outline_raw) if outline_raw else None
        return DocumentRecord(
            id=row["id"],
            original_name=row["original_name"],
            pdf_path=row["pdf_path"],
            chunks=json.loads(row["chunks_json"]),
            extraction=extraction,
            overrides=json.loads(row["overrides_json"] or "[]"),
            created_at=row["created_at"],
            outline=outline,
        )

    def set_extraction(self, doc_id: str, result: TenderExtractionResult) -> None:
        payload = result.model_dump()
        with self._conn() as c:
            c.execute(
                "UPDATE documents SET extraction_json = ? WHERE id = ?",
                (json.dumps(payload, ensure_ascii=False), doc_id),
            )
        from app.storage.result_archive import sync_document_archive

        sync_document_archive(doc_id)

    def set_overrides(self, doc_id: str, overrides: list[FieldOverride]) -> None:
        payload = [o.model_dump() for o in overrides]
        with self._conn() as c:
            c.execute(
                "UPDATE documents SET overrides_json = ? WHERE id = ?",
                (json.dumps(payload, ensure_ascii=False), doc_id),
            )
        from app.storage.result_archive import sync_document_archive

        sync_document_archive(doc_id)

    def append_override(self, doc_id: str, override: FieldOverride) -> list[FieldOverride]:
        rec = self.get(doc_id)
        if not rec:
            raise KeyError(doc_id)
        current = [FieldOverride.model_validate(o) for o in rec.overrides]
        merged: dict[str, FieldOverride] = {o.field_key: o for o in current}
        merged[override.field_key] = override
        out = list(merged.values())
        self.set_overrides(doc_id, out)
        return out


_store: Optional[DocumentStore] = None


def get_store() -> DocumentStore:
    global _store
    if _store is None:
        _store = DocumentStore(settings.data_dir / "app.db")
    return _store
