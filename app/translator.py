"""Azure Document Translation task runner with task_id isolation and usage accounting."""

import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests
from azure.storage.blob import (
    BlobSasPermissions,
    BlobServiceClient,
    ContainerSasPermissions,
    generate_blob_sas,
    generate_container_sas,
)
from werkzeug.utils import secure_filename

from app.config import Settings
from app.db import Database


def safe_display_filename(raw_name: str) -> str:
    """Sanitize a filename for display/download while preserving Unicode characters."""
    base = os.path.basename((raw_name or "").replace("\\", "/")).strip()
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", base).strip(". ")
    return cleaned or "document"


def safe_storage_filename(raw_name: str) -> str:
    """Produce an ASCII-safe filename for temp disk and Azure Blob paths."""
    display = safe_display_filename(raw_name)
    _, ext = os.path.splitext(display)
    ascii_name = secure_filename(display)
    if not ascii_name or ascii_name == ext.lstrip("."):
        return f"document{ext.lower()}"
    return ascii_name


def build_translation_headers(settings: Settings) -> dict[str, str]:
    headers = {
        "Ocp-Apim-Subscription-Key": settings.translation_key,
        "Content-Type": "application/json",
    }
    if settings.translation_region:
        headers["Ocp-Apim-Subscription-Region"] = settings.translation_region
    return headers


def create_blob_sas_url(connection_string: str, container_name: str, blob_name: str) -> str:
    client = BlobServiceClient.from_connection_string(connection_string)
    expiry_time = datetime.now(timezone.utc) + timedelta(hours=1)
    sas_token = generate_blob_sas(
        account_name=client.account_name,
        container_name=container_name,
        blob_name=blob_name,
        account_key=client.credential.account_key,
        permission=BlobSasPermissions(read=True),
        expiry=expiry_time,
    )
    return f"https://{client.account_name}.blob.core.windows.net/{container_name}/{blob_name}?{sas_token}"


def create_container_sas_url(connection_string: str, container_name: str) -> str:
    client = BlobServiceClient.from_connection_string(connection_string)
    expiry_time = datetime.now(timezone.utc) + timedelta(hours=1)
    sas_token = generate_container_sas(
        account_name=client.account_name,
        container_name=container_name,
        account_key=client.credential.account_key,
        permission=ContainerSasPermissions(write=True, list=True),
        expiry=expiry_time,
    )
    return f"https://{client.account_name}.blob.core.windows.net/{container_name}?{sas_token}"


def collect_diagnostics(settings: Settings) -> dict[str, Any]:
    """Check server-side Azure configuration and Blob Storage connectivity."""
    checks: list[dict[str, str]] = []

    endpoint_ok = bool(
        settings.translation_endpoint
        and settings.translation_endpoint.startswith("https://")
        and ".cognitiveservices.azure.com" in settings.translation_endpoint
    )
    checks.append(
        {
            "name": "TRANSLATION_ENDPOINT",
            "status": "ok" if endpoint_ok else "error",
            "detail": settings.translation_endpoint if endpoint_ok else "未設定或格式不正確。",
        }
    )

    checks.append(
        {
            "name": "TRANSLATION_KEY",
            "status": "ok" if bool(settings.translation_key) else "error",
            "detail": "已設定伺服器端金鑰。" if settings.translation_key else "未設定 TRANSLATION_KEY。",
        }
    )

    checks.append(
        {
            "name": "TRANSLATION_REGION",
            "status": "ok" if settings.translation_region else "warning",
            "detail": settings.translation_region or "未設定（區域型資源才需要）。",
        }
    )

    blob_ok = False
    blob_detail = "未設定 STORAGE_CONNECTION_STRING。"
    if settings.storage_connection_string:
        try:
            blob_service = BlobServiceClient.from_connection_string(settings.storage_connection_string)
            src_exists = blob_service.get_container_client(settings.source_container_name).exists()
            tgt_exists = blob_service.get_container_client(settings.target_container_name).exists()
            blob_ok = src_exists and tgt_exists
            blob_detail = (
                f"來源容器 {settings.source_container_name}: {src_exists}；"
                f"目標容器 {settings.target_container_name}: {tgt_exists}"
            )
        except Exception as exc:
            blob_detail = f"Blob 驗證失敗: {exc}"

    checks.append(
        {
            "name": "STORAGE_CONNECTION_STRING",
            "status": "ok" if blob_ok else "error",
            "detail": blob_detail,
        }
    )

    return {
        "checks": checks,
        "summary": {
            "ok": sum(1 for c in checks if c["status"] == "ok"),
            "warning": sum(1 for c in checks if c["status"] == "warning"),
            "error": sum(1 for c in checks if c["status"] == "error"),
        },
    }


def execute_translation_task(
    task_id: str,
    tasks: dict[str, dict[str, Any]],
    settings: Settings,
    db: Database,
    user_id: int,
    username: str,
    client_ip: str,
    local_upload_path: Path,
    display_filename: str,
    storage_filename: str,
    source_language: str,
    target_language: str,
    translate_images: bool,
) -> None:
    """Run asynchronous Azure Document Translation in a background thread with task_id isolation."""
    task = tasks[task_id]
    file_ext = os.path.splitext(display_filename)[1].lower()
    task["status_log"].append("任務初始化完成，準備開始處理...")

    if not settings.translation_endpoint or not settings.translation_key or not settings.storage_connection_string:
        msg = "伺服器尚未完整設定 TRANSLATION_ENDPOINT / TRANSLATION_KEY / STORAGE_CONNECTION_STRING。"
        task["status"] = "Failed"
        task["status_log"].append(f"❌ {msg}")
        db.record_usage_and_deduct(
            user_id=user_id,
            username=username,
            filename=display_filename,
            file_type=file_ext or "unknown",
            source_language=source_language,
            target_language=target_language,
            translate_images=translate_images,
            characters_charged=0,
            estimated_cost=0.0,
            ip_address=client_ip,
            status="Failed",
            error_message=msg,
        )
        return

    isolated_blob_name = f"{task_id}/{storage_filename}"
    source_blob_client = None
    target_blob_client = None
    characters_charged = 0
    estimated_cost = 0.0

    try:
        blob_service = BlobServiceClient.from_connection_string(settings.storage_connection_string)
        source_blob_client = blob_service.get_blob_client(
            container=settings.source_container_name, blob=isolated_blob_name
        )
        target_blob_client = blob_service.get_blob_client(
            container=settings.target_container_name, blob=isolated_blob_name
        )

        task["status_log"].append(f"步驟 1/5: 正在上傳 '{display_filename}' 至隔離暫存空間...")
        with open(local_upload_path, "rb") as data:
            source_blob_client.upload_blob(data, overwrite=True)
        task["status_log"].append(" -> 上傳完成。")

        task["status_log"].append("步驟 2/5: 正在產生 SAS 授權連結...")
        source_sas_url = create_blob_sas_url(
            settings.storage_connection_string, settings.source_container_name, isolated_blob_name
        )
        target_container_sas_url = create_container_sas_url(
            settings.storage_connection_string, settings.target_container_name
        )
        target_url_with_blob = target_container_sas_url.replace("?", f"/{isolated_blob_name}?")
        task["status_log"].append(" -> SAS 連結產生完成。")

        task["status_log"].append("步驟 3/5: 正在提交 Azure 非同步批次翻譯作業...")
        api_version = settings.document_translation_api_version
        if translate_images:
            if file_ext != ".docx":
                raise ValueError("翻譯圖片中的文字僅支援 .docx 檔案。")
            api_version = settings.document_translation_image_api_version
            task["status_log"].append(f" -> 已啟用圖片文字翻譯，使用預覽版 API: {api_version}")

        source_obj: dict[str, Any] = {"sourceUrl": source_sas_url}
        if source_language and source_language.lower() != "auto":
            source_obj["language"] = source_language

        submit_url = f"{settings.translation_endpoint}/translator/document/batches?api-version={api_version}"
        payload: dict[str, Any] = {
            "inputs": [
                {
                    "storageType": "File",
                    "source": source_obj,
                    "targets": [{"targetUrl": target_url_with_blob, "language": target_language}],
                }
            ]
        }
        if translate_images:
            payload["options"] = {"experimental": False, "translateTextWithinImage": True}

        headers = build_translation_headers(settings)
        response = requests.post(submit_url, headers=headers, json=payload, timeout=30)
        response.raise_for_status()
        operation_location = response.headers["Operation-Location"]
        task["status_log"].append(" -> 批次作業已成功提交。")

        task["status_log"].append("步驟 4/5: 正在輪詢 Azure 翻譯進度...")
        status_data: dict[str, Any] = {}
        while True:
            status_response = requests.get(operation_location, headers=headers, timeout=30)
            status_response.raise_for_status()
            status_data = status_response.json()
            current_status = status_data.get("status", "Unknown")
            task["status_log"].append(f" -> 作業狀態: {current_status}...")
            if current_status in ("Succeeded", "Failed", "Canceled", "ValidationFailed"):
                break
            time.sleep(5)

        if status_data.get("status") != "Succeeded":
            raise RuntimeError(
                f"翻譯作業失敗，狀態: {status_data.get('status')}，詳細資訊: {status_data.get('error', {})}"
            )

        summary = status_data.get("summary") or {}
        characters_charged = int(summary.get("totalCharacterCharged") or 0)
        rate = settings.image_price_per_million_chars if translate_images else settings.price_per_million_chars
        estimated_cost = round((characters_charged / 1_000_000.0) * rate, 6)

        task["status_log"].append("步驟 5/5: 翻譯成功！正在下載結果並結算用量...")
        base, ext = os.path.splitext(display_filename)
        download_display_name = f"{base}_{target_language}{ext}"
        local_download_name = f"{task_id}_{storage_filename}"
        local_download_path = settings.download_folder / local_download_name

        with open(local_download_path, "wb") as out_file:
            blob_stream = target_blob_client.download_blob()
            blob_stream.readinto(out_file)

        updated_quota = db.record_usage_and_deduct(
            user_id=user_id,
            username=username,
            filename=display_filename,
            file_type=file_ext or "unknown",
            source_language=source_language,
            target_language=target_language,
            translate_images=translate_images,
            characters_charged=characters_charged,
            estimated_cost=estimated_cost,
            ip_address=client_ip,
            status="Succeeded",
        )

        task["status"] = "Succeeded"
        task["download_storage_name"] = local_download_name
        task["download_display_name"] = download_display_name
        task["characters_charged"] = characters_charged
        task["estimated_cost"] = estimated_cost
        task["quota"] = updated_quota
        task["status_log"].append(
            f" -> 計費字元數: {characters_charged:,} 字元 | 預估扣款: {settings.currency_symbol}{estimated_cost:.4f}"
        )
        task["status_log"].append("✅ 翻譯流程完成！檔案已準備好下載。")

    except requests.HTTPError as exc:
        error_body = exc.response.text if exc.response is not None else ""
        code = exc.response.status_code if exc.response is not None else "HTTP"
        err_msg = f"HTTP {code}: {error_body or str(exc)}"
        task["status"] = "Failed"
        task["status_log"].append(f"❌ Azure 服務錯誤: {err_msg}")
        db.record_usage_and_deduct(
            user_id=user_id,
            username=username,
            filename=display_filename,
            file_type=file_ext or "unknown",
            source_language=source_language,
            target_language=target_language,
            translate_images=translate_images,
            characters_charged=0,
            estimated_cost=0.0,
            ip_address=client_ip,
            status="Failed",
            error_message=err_msg,
        )
    except Exception as exc:
        err_msg = str(exc)
        task["status"] = "Failed"
        task["status_log"].append(f"❌ 發生錯誤: {err_msg}")
        db.record_usage_and_deduct(
            user_id=user_id,
            username=username,
            filename=display_filename,
            file_type=file_ext or "unknown",
            source_language=source_language,
            target_language=target_language,
            translate_images=translate_images,
            characters_charged=0,
            estimated_cost=0.0,
            ip_address=client_ip,
            status="Failed",
            error_message=err_msg,
        )
    finally:
        task["status_log"].append("--- 清理隔離暫存資源 ---")
        try:
            if source_blob_client and source_blob_client.exists():
                source_blob_client.delete_blob()
            if target_blob_client and target_blob_client.exists():
                target_blob_client.delete_blob()
            if local_upload_path.exists():
                local_upload_path.unlink()
            task["status_log"].append(" -> 已清理來源/目標 Blob 與本地上傳暫存檔。")
        except Exception as cleanup_exc:
            task["status_log"].append(f" -> 清理時發生警告: {cleanup_exc}")
