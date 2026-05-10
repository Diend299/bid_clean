from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parent.parent.parent

# 将仓库根 .env 写入进程环境，供 huggingface_hub 读取 HF_TOKEN / HUGGING_FACE_HUB_TOKEN 等
load_dotenv(REPO_ROOT / ".env")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    openai_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("OPENAI_API_KEY", "BID_ASSEMBLER_DEEPSEEK_API_KEY"),
    )
    openai_api_base: str = Field(
        default="https://api.deepseek.com",
        validation_alias=AliasChoices("OPENAI_API_BASE", "BID_ASSEMBLER_DEEPSEEK_BASE_URL"),
    )
    llm_model: str = Field(
        default="deepseek/deepseek-chat",
        validation_alias=AliasChoices("LLM_MODEL", "BID_ASSEMBLER_DEEPSEEK_MODEL"),
    )
    #: 生成 PDF 侧边目录所用模型（默认与快模型对齐；可自行改为其它 DeepSeek / OpenAI 兼容端点）
    toc_llm_model: str = Field(
        default="deepseek/deepseek-chat",
        validation_alias=AliasChoices("TOC_LLM_MODEL", "DEEPSEEK_FLASH_MODEL"),
    )

    # instructor + litellm：TOOLS 会发 tool_choice；DeepSeek reasoner 等模型不支持，需用 json / md_json
    instructor_mode: Literal["json", "tools", "md_json"] = Field(
        default="json",
        validation_alias=AliasChoices("INSTRUCTOR_MODE"),
    )

    data_dir: Path = REPO_ROOT / "backend" / "data"
    #: 解析留档根目录：`{data_dir}/result/<doc_id>/`（含 PDF、快照 JSON；MinerU 在 mineru/）
    results_subdir: str = Field(default="result", validation_alias=AliasChoices("RESULTS_SUBDIR"))

    #: auto=有 Token 走 MinerU 否则 Docling；mineru/docling 强制
    pdf_parser_engine: Literal["auto", "docling", "mineru"] = Field(
        default="auto",
        validation_alias=AliasChoices("PDF_PARSER_ENGINE"),
    )
    mineru_api_token: str = Field(
        default="",
        validation_alias=AliasChoices("MINERU_API_TOKEN", "MINERU_API_KEY"),
    )
    mineru_base_url: str = Field(
        default="https://mineru.net",
        validation_alias=AliasChoices("MINERU_BASE_URL"),
    )
    mineru_model_version: str = Field(
        default="vlm",
        validation_alias=AliasChoices("MINERU_MODEL_VERSION"),
    )
    mineru_language: str = Field(default="ch", validation_alias=AliasChoices("MINERU_LANGUAGE"))
    mineru_is_ocr: bool = Field(default=False, validation_alias=AliasChoices("MINERU_IS_OCR"))
    mineru_enable_formula: bool = Field(
        default=True, validation_alias=AliasChoices("MINERU_ENABLE_FORMULA")
    )
    mineru_enable_table: bool = Field(
        default=True, validation_alias=AliasChoices("MINERU_ENABLE_TABLE")
    )
    mineru_poll_interval_sec: float = Field(
        default=4.0, validation_alias=AliasChoices("MINERU_POLL_INTERVAL_SEC")
    )
    mineru_poll_timeout_sec: float = Field(
        default=900.0, validation_alias=AliasChoices("MINERU_POLL_TIMEOUT_SEC")
    )
    #: True：保存 MinerU zip，并解压到 data/result/<doc_id>/mineru/extracted/（旧数据仍可读 mineru_extractions）
    mineru_keep_extracted: bool = Field(
        default=True, validation_alias=AliasChoices("MINERU_KEEP_EXTRACTED")
    )
    #: 旧版目录名，仅用于回溯尚未迁移目录下的解压结果
    mineru_extractions_subdir: str = Field(
        default="mineru_extractions", validation_alias=AliasChoices("MINERU_EXTRACTIONS_SUBDIR")
    )
    #: 仅当 mineru_keep_extracted 解压落盘后为 True：为 image/chart 生成 Markdown 引用 /api/documents/<id>/mineru-assets/...
    mineru_emit_image_chunks: bool = Field(
        default=False, validation_alias=AliasChoices("MINERU_EMIT_IMAGE_CHUNKS")
    )


settings = Settings()
