"""
MinerU 云端精准解析 API（v4 批量上传）。

文档：https://mineru.net/apiManage/docs
流程：申请上传 URL → PUT PDF → 轮询 batch 结果 → 下载 zip。
"""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from typing import Any

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


def _unwrap(resp: dict[str, Any]) -> dict[str, Any]:
    if resp.get("code") != 0:
        raise RuntimeError(resp.get("msg") or str(resp))
    data = resp.get("data")
    if not isinstance(data, dict):
        raise RuntimeError(f"MinerU 响应缺少 data: {resp}")
    return data


async def fetch_mineru_zip_bytes(pdf_path: Path, data_id: str) -> bytes:
    token = (settings.mineru_api_token or "").strip()
    if not token:
        raise ValueError("使用 MinerU 解析须配置环境变量 MINERU_API_TOKEN（或 MINERU_API_KEY）")

    base = settings.mineru_base_url.rstrip("/")
    batch_url = f"{base}/api/v4/file-urls/batch"
    headers_json = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "*/*",
    }

    fname = pdf_path.name or "document.pdf"

    timeout = httpx.Timeout(settings.mineru_poll_timeout_sec + 120.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        submit_body: dict[str, Any] = {
            "files": [{"name": fname, "data_id": data_id, "is_ocr": settings.mineru_is_ocr}],
            "model_version": settings.mineru_model_version,
            "enable_formula": settings.mineru_enable_formula,
            "enable_table": settings.mineru_enable_table,
            "language": settings.mineru_language,
        }
        logger.info("MinerU: 申请批量上传 URL, file=%s data_id=%s model=%s", fname, data_id, settings.mineru_model_version)
        r = await client.post(batch_url, headers=headers_json, json=submit_body)
        if r.status_code >= 400:
            try:
                detail = r.json()
            except Exception:
                detail = r.text
            raise RuntimeError(
                f"MinerU 申请上传失败 HTTP {r.status_code}（请检查 MINERU_API_TOKEN 是否为官网「精准解析」Token）: {detail}"
            )
        payload = _unwrap(r.json())

        batch_id = payload.get("batch_id")
        urls = payload.get("file_urls") or []
        if not batch_id or not urls:
            raise RuntimeError(f"MinerU 未返回 batch_id/file_urls: {payload}")

        pdf_bytes = pdf_path.read_bytes()
        put_url = urls[0]
        logger.info("MinerU: PUT 上传 PDF (%s bytes) …", len(pdf_bytes))
        put_res = await client.put(put_url, content=pdf_bytes)
        put_res.raise_for_status()

        poll_url = f"{base}/api/v4/extract-results/batch/{batch_id}"
        deadline = time.monotonic() + settings.mineru_poll_timeout_sec
        interval = settings.mineru_poll_interval_sec

        await asyncio.sleep(1.0)

        full_zip_url: str | None = None
        while time.monotonic() < deadline:
            await asyncio.sleep(interval)
            pr = await client.get(poll_url, headers=headers_json)
            pr.raise_for_status()
            pdata = _unwrap(pr.json())
            results = pdata.get("extract_result") or []
            if not results:
                logger.debug("MinerU poll: no extract_result yet batch_id=%s", batch_id)
                continue
            first = results[0]
            state = first.get("state") or ""
            err_msg = first.get("err_msg") or ""

            if state == "failed":
                raise RuntimeError(f"MinerU 解析失败: {err_msg or state}")

            prog = first.get("extract_progress") or {}
            if isinstance(prog, dict):
                ex = prog.get("extracted_pages")
                tt = prog.get("total_pages")
                if ex is not None and tt is not None:
                    logger.info("MinerU: 解析进度 extracted_pages=%s/%s state=%s", ex, tt, state)

            if state == "done":
                full_zip_url = first.get("full_zip_url")
                if full_zip_url:
                    break
                raise RuntimeError(f"MinerU state=done 但未返回 full_zip_url: {first}")

            logger.debug("MinerU poll state=%s batch_id=%s", state, batch_id)

        if not full_zip_url:
            raise TimeoutError(
                f"MinerU 解析超时（{settings.mineru_poll_timeout_sec}s），batch_id={batch_id}"
            )

        logger.info("MinerU: 下载结果 zip …")
        zr = await client.get(full_zip_url)
        zr.raise_for_status()
        return zr.content
