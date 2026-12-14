"""Application configuration loaded from environment variables."""

import os
from dataclasses import dataclass
from pathlib import Path


def _clean_admin_path(raw: str) -> str:
    cleaned = (raw or "admin").strip().strip("/")
    if not cleaned or "/" in cleaned:
        return "admin"
    return cleaned


@dataclass(frozen=True)
class Settings:
    translation_endpoint: str
    translation_key: str
    translation_region: str
    document_translation_api_version: str
    document_translation_image_api_version: str
    storage_connection_string: str
    source_container_name: str
    target_container_name: str
    currency_symbol: str
    price_per_million_chars: float
    image_price_per_million_chars: float
    default_quota_type: str
    default_quota_amount: float
    admin_path: str
    admin_username: str
    admin_password: str
    secret_key: str
    db_path: Path
    upload_folder: Path
    download_folder: Path
    max_upload_mb: int
    retention_days: int
    session_ttl_hours: int
    footer_text: str


def get_settings() -> Settings:
    default_qtype = os.getenv("DEFAULT_QUOTA_TYPE", "monthly").strip().lower()
    if default_qtype not in ("monthly", "total"):
        default_qtype = "monthly"

    return Settings(
        translation_endpoint=os.getenv("TRANSLATION_ENDPOINT", "").strip().rstrip("/"),
        translation_key=os.getenv("TRANSLATION_KEY", "").strip(),
        translation_region=os.getenv("TRANSLATION_REGION", "").strip(),
        document_translation_api_version=os.getenv("DOCUMENT_TRANSLATION_API_VERSION", "2024-05-01").strip(),
        document_translation_image_api_version=os.getenv(
            "DOCUMENT_TRANSLATION_IMAGE_API_VERSION", "2024-11-01-preview"
        ).strip(),
        storage_connection_string=os.getenv("STORAGE_CONNECTION_STRING", "").strip(),
        source_container_name=os.getenv("SOURCE_CONTAINER_NAME", "file").strip() or "file",
        target_container_name=os.getenv("TARGET_CONTAINER_NAME", "fileok").strip() or "fileok",
        currency_symbol=os.getenv("CURRENCY_SYMBOL", "$").strip() or "$",
        price_per_million_chars=float(os.getenv("PRICE_PER_MILLION_CHARS", "15.0")),
        image_price_per_million_chars=float(os.getenv("IMAGE_PRICE_PER_MILLION_CHARS", "15.0")),
        default_quota_type=default_qtype,
        default_quota_amount=float(os.getenv("DEFAULT_QUOTA_AMOUNT", "10.0")),
        admin_path=_clean_admin_path(os.getenv("ADMIN_PATH", "admin")),
        admin_username=os.getenv("ADMIN_USERNAME", "admin").strip() or "admin",
        admin_password=os.getenv("ADMIN_PASSWORD", "admin123456"),
        secret_key=os.getenv("SECRET_KEY", "dev-insecure-secret-change-in-production"),
        db_path=Path(os.getenv("DB_PATH", "/app/data/app.db")),
        upload_folder=Path(os.getenv("UPLOAD_FOLDER", "/app/uploads")),
        download_folder=Path(os.getenv("DOWNLOAD_FOLDER", "/app/downloads")),
        max_upload_mb=int(os.getenv("MAX_UPLOAD_MB", "40")),
        retention_days=int(os.getenv("RETENTION_DAYS", "90")),
        session_ttl_hours=int(os.getenv("SESSION_TTL_HOURS", "168")),
        footer_text=os.getenv("FOOTER_TEXT", "").strip(),
    )
