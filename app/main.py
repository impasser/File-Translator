"""Flask application entrypoint for File-Translator."""

import hmac
import threading
import time
import uuid
from functools import wraps
from pathlib import Path
from typing import Any, Callable

from flask import Flask, jsonify, make_response, render_template, request, send_from_directory

from app.auth import (
    create_session_token,
    extract_client_ip,
    verify_password,
    verify_session_token,
)
from app.config import get_settings
from app.db import Database
from app.translator import (
    collect_diagnostics,
    execute_translation_task,
    safe_display_filename,
    safe_storage_filename,
)

USER_COOKIE_NAME = "ft_user_session"
ADMIN_COOKIE_NAME = "ft_admin_session"

settings = get_settings()
settings.upload_folder.mkdir(parents=True, exist_ok=True)
settings.download_folder.mkdir(parents=True, exist_ok=True)
db = Database(settings.db_path)

app = Flask(__name__, template_folder="templates", static_folder="static")
app.config["MAX_CONTENT_LENGTH"] = settings.max_upload_mb * 1024 * 1024

tasks: dict[str, dict[str, Any]] = {}


def _get_current_user() -> dict[str, Any] | None:
    token = request.cookies.get(USER_COOKIE_NAME)
    payload = verify_session_token(token, settings.secret_key)
    if not payload or payload.get("role") != "user":
        return None
    user_id = payload.get("user_id")
    if not isinstance(user_id, int):
        return None
    user = db.get_user_by_id(user_id)
    if not user or not user["is_active"]:
        return None
    return user


def _is_admin_authenticated() -> bool:
    token = request.cookies.get(ADMIN_COOKIE_NAME)
    payload = verify_session_token(token, settings.secret_key)
    return bool(payload and payload.get("role") == "admin")


def require_user(fn: Callable[..., Any]) -> Callable[..., Any]:
    @wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        user = _get_current_user()
        if not user:
            return jsonify({"error": "請先登入後再操作"}), 401
        return fn(user, *args, **kwargs)

    return wrapper


def require_admin(fn: Callable[..., Any]) -> Callable[..., Any]:
    @wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        if not _is_admin_authenticated():
            return jsonify({"error": "管理員未登入或工作階段已過期"}), 401
        return fn(*args, **kwargs)

    return wrapper


def _set_auth_cookie(resp: Any, cookie_name: str, token: str) -> Any:
    resp.set_cookie(
        cookie_name,
        token,
        max_age=settings.session_ttl_hours * 3600,
        httponly=True,
        samesite="Lax",
    )
    return resp


# --- Public & User Routes ---

@app.route("/", methods=["GET"])
def index() -> Any:
    return render_template(
        "index.html",
        currency_symbol=settings.currency_symbol,
        max_upload_mb=settings.max_upload_mb,
        price_per_million_chars=settings.price_per_million_chars,
        image_price_per_million_chars=settings.image_price_per_million_chars,
        footer_text=settings.footer_text,
    )


@app.route("/api/me", methods=["GET"])
def api_me() -> Any:
    user = _get_current_user()
    if not user:
        return jsonify({"authenticated": False})
    quota = db.get_user_quota_summary(user["id"])
    return jsonify(
        {
            "authenticated": True,
            "user": {
                "id": user["id"],
                "username": user["username"],
                "display_name": user["display_name"] or user["username"],
            },
            "quota": quota,
            "currency_symbol": settings.currency_symbol,
        }
    )


@app.route("/api/login", methods=["POST"])
def api_login() -> Any:
    data = request.get_json(silent=True) or {}
    username = str(data.get("username", "")).strip()
    password = str(data.get("password", ""))
    ip_address = extract_client_ip(request)
    user_agent = request.headers.get("User-Agent", "")

    if not username or not password:
        db.log_login(username or "(empty)", ip_address, user_agent, False, "帳號或密碼為空")
        return jsonify({"error": "請輸入帳號與密碼"}), 400

    user = db.get_user_by_username(username)
    if not user or not verify_password(password, user["password_hash"]):
        db.log_login(username, ip_address, user_agent, False, "帳號或密碼錯誤", user_id=user["id"] if user else None)
        return jsonify({"error": "帳號或密碼錯誤"}), 401

    if not user["is_active"]:
        db.log_login(username, ip_address, user_agent, False, "帳號已停用", user_id=user["id"])
        return jsonify({"error": "此帳號已被停用，請聯繫管理員"}), 403

    db.log_login(username, ip_address, user_agent, True, "登入成功", user_id=user["id"])
    token = create_session_token(
        {"role": "user", "user_id": user["id"], "username": user["username"]},
        settings.secret_key,
        settings.session_ttl_hours,
    )
    quota = db.get_user_quota_summary(user["id"])
    resp = make_response(
        jsonify(
            {
                "authenticated": True,
                "user": {
                    "id": user["id"],
                    "username": user["username"],
                    "display_name": user["display_name"] or user["username"],
                },
                "quota": quota,
                "currency_symbol": settings.currency_symbol,
            }
        )
    )
    return _set_auth_cookie(resp, USER_COOKIE_NAME, token)


@app.route("/api/logout", methods=["POST"])
def api_logout() -> Any:
    resp = make_response(jsonify({"ok": True}))
    resp.delete_cookie(USER_COOKIE_NAME)
    return resp


@app.route("/api/my-history", methods=["GET"])
@require_user
def api_my_history(user: dict[str, Any]) -> Any:
    logs = db.list_usage_logs(username=user["username"], limit=30)
    # Filter exact username match
    exact_logs = [item for item in logs if item["username"] == user["username"]]
    return jsonify({"items": exact_logs, "currency_symbol": settings.currency_symbol})


@app.route("/translate", methods=["POST"])
@require_user
def translate(user: dict[str, Any]) -> Any:
    quota = db.get_user_quota_summary(user["id"])
    if not quota or quota["remaining_amount"] <= 0:
        return jsonify({"error": "您的翻譯額度已用盡，請聯繫管理員調整額度。"}), 403

    if "file" not in request.files:
        return jsonify({"error": "請選擇要上傳的檔案"}), 400
    file = request.files["file"]
    if not file.filename:
        return jsonify({"error": "未選擇檔案"}), 400

    source_language = str(request.form.get("source_language", "")).strip()
    target_language = str(request.form.get("target_language", "")).strip()
    translate_images = "translate_images" in request.form
    if not source_language or not target_language:
        return jsonify({"error": "請選擇來源與目標語言"}), 400

    task_id = str(uuid.uuid4())
    display_name = safe_display_filename(file.filename)
    storage_name = safe_storage_filename(file.filename)
    local_upload_path = settings.upload_folder / f"{task_id}_{storage_name}"
    file.save(local_upload_path)

    client_ip = extract_client_ip(request)
    tasks[task_id] = {
        "user_id": user["id"],
        "status": "Pending",
        "status_log": [],
        "characters_charged": None,
        "estimated_cost": None,
        "quota": quota,
    }

    worker = threading.Thread(
        target=execute_translation_task,
        args=(
            task_id,
            tasks,
            settings,
            db,
            user["id"],
            user["username"],
            client_ip,
            local_upload_path,
            display_name,
            storage_name,
            source_language,
            target_language,
            translate_images,
        ),
        daemon=True,
    )
    worker.start()
    return jsonify({"task_id": task_id})


@app.route("/status/<task_id>", methods=["GET"])
@require_user
def status(user: dict[str, Any], task_id: str) -> Any:
    task = tasks.get(task_id)
    if not task or task.get("user_id") != user["id"]:
        return jsonify({"error": "找不到任務"}), 404
    return jsonify(
        {
            "status": task.get("status"),
            "status_log": task.get("status_log", []),
            "characters_charged": task.get("characters_charged"),
            "estimated_cost": task.get("estimated_cost"),
            "quota": task.get("quota"),
            "currency_symbol": settings.currency_symbol,
            "download_display_name": task.get("download_display_name"),
        }
    )


@app.route("/download/<task_id>", methods=["GET"])
@require_user
def download(user: dict[str, Any], task_id: str) -> Any:
    task = tasks.get(task_id)
    if not task or task.get("user_id") != user["id"] or task.get("status") != "Succeeded":
        return "檔案尚未準備好或任務失敗。", 404
    return send_from_directory(
        settings.download_folder,
        task["download_storage_name"],
        as_attachment=True,
        download_name=task["download_display_name"],
    )


# --- Admin Portal Routes (configurable via ADMIN_PATH) ---

ADMIN_PATH = settings.admin_path


@app.route(f"/{ADMIN_PATH}", methods=["GET"])
def admin_page() -> Any:
    return render_template(
        "admin.html",
        admin_path=ADMIN_PATH,
        currency_symbol=settings.currency_symbol,
        default_quota_type=settings.default_quota_type,
        default_quota_amount=settings.default_quota_amount,
    )


@app.route(f"/api/{ADMIN_PATH}/me", methods=["GET"])
def admin_me() -> Any:
    if not _is_admin_authenticated():
        return jsonify({"authenticated": False})
    return jsonify({"authenticated": True, "username": settings.admin_username})


@app.route(f"/api/{ADMIN_PATH}/login", methods=["POST"])
def admin_login() -> Any:
    data = request.get_json(silent=True) or {}
    username = str(data.get("username", "")).strip()
    password = str(data.get("password", ""))

    valid_user = hmac.compare_digest(username, settings.admin_username)
    valid_pass = hmac.compare_digest(password, settings.admin_password)
    if not (valid_user and valid_pass):
        return jsonify({"error": "管理員帳號或密碼錯誤"}), 401

    token = create_session_token(
        {"role": "admin", "username": settings.admin_username},
        settings.secret_key,
        settings.session_ttl_hours,
    )
    resp = make_response(jsonify({"authenticated": True, "username": settings.admin_username}))
    return _set_auth_cookie(resp, ADMIN_COOKIE_NAME, token)


@app.route(f"/api/{ADMIN_PATH}/logout", methods=["POST"])
def admin_logout() -> Any:
    resp = make_response(jsonify({"ok": True}))
    resp.delete_cookie(ADMIN_COOKIE_NAME)
    return resp


@app.route(f"/api/{ADMIN_PATH}/users", methods=["GET"])
@require_admin
def admin_list_users() -> Any:
    return jsonify({"users": db.list_users_with_usage(), "currency_symbol": settings.currency_symbol})


@app.route(f"/api/{ADMIN_PATH}/users", methods=["POST"])
@require_admin
def admin_create_user() -> Any:
    data = request.get_json(silent=True) or {}
    username = str(data.get("username", "")).strip()
    display_name = str(data.get("display_name", "")).strip()
    password = str(data.get("password", ""))
    quota_type = str(data.get("quota_type", settings.default_quota_type))
    try:
        quota_limit = float(data.get("quota_limit", settings.default_quota_amount))
    except (TypeError, ValueError):
        return jsonify({"error": "額度格式不正確"}), 400

    if not username or len(username) < 2:
        return jsonify({"error": "帳號至少需要 2 個字元"}), 400
    if len(password) < 4:
        return jsonify({"error": "密碼至少需要 4 個字元"}), 400
    if db.get_user_by_username(username):
        return jsonify({"error": "此帳號已存在"}), 409

    user = db.create_user(
        username=username,
        password=password,
        display_name=display_name,
        quota_type=quota_type,
        quota_limit=quota_limit,
    )
    return jsonify({"user": user}), 201


@app.route(f"/api/{ADMIN_PATH}/users/<int:user_id>", methods=["PATCH"])
@require_admin
def admin_update_user(user_id: int) -> Any:
    data = request.get_json(silent=True) or {}
    password = data.get("password")
    if password is not None and password != "" and len(str(password)) < 4:
        return jsonify({"error": "新密碼至少需要 4 個字元"}), 400

    quota_limit = None
    if "quota_limit" in data and data["quota_limit"] is not None:
        try:
            quota_limit = float(data["quota_limit"])
        except (TypeError, ValueError):
            return jsonify({"error": "額度格式不正確"}), 400

    updated = db.update_user(
        user_id=user_id,
        display_name=data.get("display_name"),
        password=str(password) if password else None,
        quota_type=data.get("quota_type"),
        quota_limit=quota_limit,
        is_active=data.get("is_active"),
    )
    if not updated:
        return jsonify({"error": "找不到使用者"}), 404
    return jsonify({"user": updated})


@app.route(f"/api/{ADMIN_PATH}/users/<int:user_id>", methods=["DELETE"])
@require_admin
def admin_delete_user(user_id: int) -> Any:
    if not db.delete_user(user_id):
        return jsonify({"error": "找不到使用者"}), 404
    return jsonify({"ok": True})


@app.route(f"/api/{ADMIN_PATH}/usage-logs", methods=["GET"])
@require_admin
def admin_usage_logs() -> Any:
    username = request.args.get("username") or None
    status_filter = request.args.get("status") or None
    limit = int(request.args.get("limit", "200"))
    return jsonify(
        {
            "logs": db.list_usage_logs(username=username, status=status_filter, limit=limit),
            "currency_symbol": settings.currency_symbol,
        }
    )


@app.route(f"/api/{ADMIN_PATH}/login-logs", methods=["GET"])
@require_admin
def admin_login_logs() -> Any:
    limit = int(request.args.get("limit", "200"))
    return jsonify({"logs": db.list_login_logs(limit=limit)})


@app.route(f"/api/{ADMIN_PATH}/diagnostics", methods=["GET"])
@require_admin
def admin_diagnostics() -> Any:
    return jsonify(collect_diagnostics(settings))


@app.route(f"/api/{ADMIN_PATH}/maintenance/cleanup", methods=["POST"])
@require_admin
def admin_cleanup() -> Any:
    res = db.cleanup_old_logs(settings.retention_days)
    # Also remove downloaded files older than 24 hours to save container disk space
    removed_files = 0
    cutoff_ts = time.time() - 24 * 3600
    for item in Path(settings.download_folder).iterdir():
        if item.is_file() and item.stat().st_mtime < cutoff_ts:
            item.unlink(missing_ok=True)
            removed_files += 1
    res["removed_download_files"] = removed_files
    return jsonify(res)


if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=8000)
