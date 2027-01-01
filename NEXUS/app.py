"""
NEXUS — Accessible Intelligent File Automation Assistant
Flask Backend Application.

Provides safe, session-authorized API endpoints powering all three equal
interaction modes:
  1. Voice commands (SpeechRecognition + live visual captions)
  2. Text commands (no microphone required)
  3. Manual buttons (traditional accessible navigation)
"""

from __future__ import annotations

import logging
import os
import re
import secrets
import threading
from datetime import timedelta
from pathlib import Path
from typing import Any

from flask import (
    Flask,
    Response,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

import database
import organizer
import reports

APP_ROOT = Path(__file__).resolve().parent
LOGS_DIR = APP_ROOT / "logs"
LOGS_DIR.mkdir(parents=True, exist_ok=True)
(APP_ROOT / "static" / "images").mkdir(parents=True, exist_ok=True)

app = Flask(__name__, template_folder="templates", static_folder="static")
app.config["SECRET_KEY"] = os.environ.get("NEXUS_SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=8)

logger = logging.getLogger("nexus.app")
if not logger.handlers:
    file_handler = logging.FileHandler(LOGS_DIR / "nexus.log", encoding="utf-8")
    file_handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
    )
    logger.addHandler(file_handler)
    logger.setLevel(logging.INFO)

database.init_db()

# Server-side state keyed by session token so arbitrary local paths are never
# accepted directly by /api/scan or /api/organize.
_STATE_LOCK = threading.Lock()
_SESSION_STATE: dict[str, dict[str, Any]] = {}


def _get_sid() -> str:
    sid = session.get("nexus_sid")
    if not sid:
        sid = secrets.token_urlsafe(24)
        session["nexus_sid"] = sid
        session.permanent = True
    return sid


def _get_user_state() -> dict[str, Any]:
    sid = _get_sid()
    with _STATE_LOCK:
        return dict(_SESSION_STATE.get(sid, {}))


def _update_user_state(**kwargs: Any) -> dict[str, Any]:
    sid = _get_sid()
    with _STATE_LOCK:
        state = _SESSION_STATE.setdefault(sid, {})
        state.update(kwargs)
        return dict(state)


def _clear_preview_state() -> None:
    sid = _get_sid()
    with _STATE_LOCK:
        state = _SESSION_STATE.get(sid)
        if state:
            state.pop("preview_token", None)
            state.pop("preview_data", None)


def _is_local_request() -> bool:
    """Allow native OS folder picking and manual registration only from localhost."""
    remote = request.remote_addr or ""
    return remote in ("127.0.0.1", "::1", "localhost")


def _build_session_payload() -> dict[str, Any]:
    state = _get_user_state()
    preview = state.get("preview_data")
    return {
        "has_folder": bool(state.get("folder_path")),
        "folder_token": state.get("folder_token"),
        "folder_name": state.get("folder_name"),
        "folder_path": state.get("folder_path"),
        "file_count_hint": state.get("file_count_hint"),
        "has_preview": bool(preview and state.get("preview_token")),
        "preview_token": state.get("preview_token"),
        "preview_summary": {
            "total_files": preview["total_files"],
            "supported_files": preview["supported_files"],
            "unknown_files": preview["unknown_files"],
            "categories_affected": preview["categories_affected"],
            "category_counts": preview["category_counts"],
            "all_category_counts": preview["all_category_counts"],
            "duplicate_renames": preview["duplicate_renames"],
        }
        if preview
        else None,
        "last_completion": state.get("last_completion"),
    }


def _parse_assistant_command(raw_text: str, state: dict[str, Any]) -> dict[str, Any]:
    """
    Interpret natural voice or text commands using deterministic Python intent
    matching and return a structured response connected to real app actions.

    Never triggers file organization without explicit confirmation.
    """
    cleaned = re.sub(r"[^a-z0-9\s]", "", (raw_text or "").lower()).strip()
    has_folder = bool(state.get("folder_path"))
    preview = state.get("preview_data")
    has_preview = bool(preview and state.get("preview_token"))

    if not cleaned:
        return {
            "intent": "empty",
            "status": "READY",
            "reply": "Please type or say a command. You can try “Organize my files,” “Scan my files,” or “Help me.”",
            "action": "none",
        }

    # Explicit help
    if cleaned in ("help", "help me", "what can you do", "commands", "show commands") or "help me" in cleaned:
        return {
            "intent": "help",
            "status": "READY",
            "reply": (
                "Here are commands you can speak or type anytime: "
                "“Select a folder”, “Scan my files”, “Organize my files”, "
                "“Organize my downloads”, “Show my documents”, “Show my recent activity”, "
                "“How many files were organized?”, “Generate a report”, or “Go to homepage”."
            ),
            "action": "none",
        }

    # Greetings
    if any(p in cleaned for p in ("hello nexus", "hi nexus", "hey nexus")) or cleaned in ("hello", "hi", "hey"):
        return {
            "intent": "greeting",
            "status": "READY",
            "reply": "Hello! Welcome to NEXUS. You can speak, type, or click — how can I help organize your files today?",
            "action": "none",
        }

    # Explicit confirmation (only meaningful when preview is awaiting confirmation)
    if cleaned in ("yes", "confirm", "confirm and organize", "organize them", "go ahead", "proceed", "yes organize them", "yes please"):
        if has_preview and preview and preview.get("total_files", 0) > 0:
            return {
                "intent": "confirm_organize",
                "status": "ORGANIZING",
                "reply": f"Confirmed! Organizing {preview['total_files']} files safely now.",
                "action": "execute_confirmed_organize",
                "preview_token": state.get("preview_token"),
            }
        return {
            "intent": "confirm_without_preview",
            "status": "READY",
            "reply": "There is no preview waiting for confirmation yet. First select a folder and scan your files.",
            "action": "prompt_select_folder" if not has_folder else "scan_folder",
        }

    # Cancel confirmation
    if cleaned in ("no", "cancel", "stop", "never mind", "dont organize", "do not organize"):
        if has_preview:
            return {
                "intent": "cancel_preview",
                "status": "READY",
                "reply": "Cancelled. No files were moved and your folder remains unchanged.",
                "action": "cancel_preview",
            }
        return {
            "intent": "cancel_idle",
            "status": "READY",
            "reply": "No problem. Nothing was changed.",
            "action": "none",
        }

    # Stats query
    if any(p in cleaned for p in ("how many files", "files organized", "files were organized", "total organized", "stats", "statistics")):
        stats = database.get_stats()
        total = stats["total_organized"]
        runs = stats["total_batches"]
        if total == 0:
            msg = "You have not organized any files yet. Select a folder whenever you are ready."
        else:
            msg = f"NEXUS has organized {total} file{'s' if total != 1 else ''} across {runs} run{'s' if runs != 1 else ''}."
        return {
            "intent": "stats",
            "status": "READY",
            "reply": msg,
            "action": "none",
            "stats": stats,
        }

    # Downloads request (always requires explicit user folder choice — never auto-scans!)
    if "my download" in cleaned or "downloads folder" in cleaned or "organize download" in cleaned or "organise download" in cleaned:
        return {
            "intent": "organize_downloads",
            "status": "READY",
            "reply": "For your privacy, please select your Downloads folder using the folder picker so I can scan it safely.",
            "action": "prompt_select_folder",
        }

    # Download CSV report
    if any(p in cleaned for p in ("report", "csv", "export", "download my report", "download the report")):
        return {
            "intent": "report",
            "status": "COMPLETED",
            "reply": "Sure! Generating and downloading your CSV automation report now.",
            "action": "download_report",
            "url": url_for("api_report"),
        }

    # Show documents (either in preview or activity history)
    if "document" in cleaned or "my pdf" in cleaned or "pdfs" in cleaned:
        if has_preview and preview:
            doc_count = preview.get("all_category_counts", {}).get("Documents", 0)
            return {
                "intent": "show_documents_preview",
                "status": "AWAITING CONFIRMATION",
                "reply": f"I found {doc_count} document{'s' if doc_count != 1 else ''} in your preview. Opening your Documents view.",
                "action": "show_documents",
                "url": url_for("preview_page") + "?category=Documents",
            }
        return {
            "intent": "show_documents_activity",
            "status": "READY",
            "reply": "Showing your organized Documents in Activity History.",
            "action": "navigate",
            "url": url_for("activity_page") + "?category=Documents",
        }

    # Activity / History
    if any(p in cleaned for p in ("activity", "history", "recent", "log")):
        return {
            "intent": "activity",
            "status": "READY",
            "reply": "Here is your recent automation activity.",
            "action": "navigate",
            "url": url_for("activity_page"),
        }

    # Homepage
    if any(p in cleaned for p in ("homepage", "home page", "go home")) or cleaned == "home":
        return {
            "intent": "home",
            "status": "READY",
            "reply": "Taking you to the homepage.",
            "action": "navigate",
            "url": url_for("index"),
        }

    # Downloads request (always requires explicit user folder choice — never auto-scans!)
    if "download" in cleaned:
        return {
            "intent": "organize_downloads",
            "status": "READY",
            "reply": "For your privacy, please select your Downloads folder using the folder picker so I can scan it safely.",
            "action": "prompt_select_folder",
        }

    # Explicit folder selection
    if any(p in cleaned for p in ("select a folder", "select folder", "choose folder", "choose a folder", "pick a folder", "open folder")):
        return {
            "intent": "select_folder",
            "status": "READY",
            "reply": "Sure! Please select the folder you want me to organize.",
            "action": "prompt_select_folder",
        }

    # Scan files
    if "scan" in cleaned or "preview" in cleaned or "check my files" in cleaned:
        if not has_folder:
            return {
                "intent": "scan_needs_folder",
                "status": "READY",
                "reply": "Sure! Please select a folder first so I can scan your files safely.",
                "action": "prompt_select_folder",
            }
        return {
            "intent": "scan_folder",
            "status": "PROCESSING",
            "reply": f"Scanning “{state.get('folder_name', 'your folder')}” now…",
            "action": "scan_folder",
        }

    # Organize files
    if any(p in cleaned for p in ("organize", "organise", "sort my files", "clean my folder", "tidy")):
        if not has_folder:
            return {
                "intent": "organize_needs_folder",
                "status": "READY",
                "reply": "Sure! Please select the folder you want me to organize.",
                "action": "prompt_select_folder",
            }
        if has_preview and preview:
            count = preview.get("total_files", 0)
            if count == 0:
                return {
                    "intent": "organize_empty",
                    "status": "READY",
                    "reply": "This folder has no top-level files to organize. Subfolders remain untouched.",
                    "action": "none",
                }
            return {
                "intent": "awaiting_confirm",
                "status": "AWAITING CONFIRMATION",
                "reply": f"I found {count} file{'s' if count != 1 else ''}. Would you like me to organize them?",
                "action": "show_confirm_prompt",
                "url": url_for("preview_page"),
            }
        return {
            "intent": "scan_then_confirm",
            "status": "PROCESSING",
            "reply": "Scanning your folder first to show a safe preview before anything is moved…",
            "action": "scan_folder",
        }

    return {
        "intent": "unknown",
        "status": "READY",
        "reply": (
            "I didn't quite catch that command. Try “Select a folder”, “Scan my files”, "
            "“Organize my files”, “Show my documents”, “Show my recent activity”, “Generate a report”, or “Help me”."
        ),
        "action": "none",
    }


# ---------------------------------------------------------------------------
# Page Routes
# ---------------------------------------------------------------------------


@app.route("/")
def index():
    """Render the NEXUS homepage with Talk, Type, and Manual modes."""
    return render_template(
        "index.html",
        active_page="home",
        session_state=_build_session_payload(),
        categories=organizer.ALL_CATEGORIES,
    )


@app.route("/organize")
def organize_page():
    """Render the workspace focused on the manual step-by-step flow."""
    return render_template(
        "index.html",
        active_page="organize",
        focus_workspace=True,
        session_state=_build_session_payload(),
        categories=organizer.ALL_CATEGORIES,
    )


@app.route("/preview")
def preview_page():
    """Render the organization preview, confirmation, and completion view."""
    state = _get_user_state()
    initial_category = request.args.get("category", "All")
    if initial_category not in organizer.ALL_CATEGORIES and initial_category != "All":
        initial_category = "All"
    return render_template(
        "preview.html",
        active_page="organize",
        session_state=_build_session_payload(),
        preview=state.get("preview_data"),
        preview_token=state.get("preview_token"),
        initial_category=initial_category,
        categories=organizer.ALL_CATEGORIES,
    )


@app.route("/activity")
def activity_page():
    """Render the SQLite automation history page with search and filters."""
    initial_category = request.args.get("category", "All")
    if initial_category not in organizer.ALL_CATEGORIES and initial_category != "All":
        initial_category = "All"
    stats = database.get_stats()
    history = database.get_history(category=initial_category, limit=300)
    return render_template(
        "activity.html",
        active_page="activity",
        stats=stats,
        history=history,
        initial_category=initial_category,
        categories=organizer.ALL_CATEGORIES,
    )


@app.route("/about")
def about_page():
    """Navigate cleanly to the accessibility & overview section."""
    return redirect(url_for("index") + "#about")


# ---------------------------------------------------------------------------
# API Routes
# ---------------------------------------------------------------------------


@app.route("/api/health", methods=["GET"])
def api_health():
    return jsonify({"status": "ok", "app": "NEXUS"})


@app.route("/api/session-state", methods=["GET"])
def api_session_state():
    return jsonify({"ok": True, "state": _build_session_payload()})


@app.route("/api/command", methods=["POST"])
def api_command():
    """
    Unified Python command endpoint shared by BOTH Voice and Text inputs.
    """
    payload = request.get_json(silent=True) or {}
    text = str(payload.get("command", "")).strip()
    source = str(payload.get("source", "text")).lower()
    if source not in ("voice", "text"):
        source = "text"

    state = _get_user_state()
    result = _parse_assistant_command(text, state)
    result["ok"] = True
    result["source"] = source
    result["heard"] = text
    return jsonify(result)


@app.route("/api/select-folder", methods=["POST"])
def api_select_folder():
    """Open the native local OS folder picker dialog and register the folder."""
    if not _is_local_request():
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "Folder selection is only allowed directly from this computer.",
                }
            ),
            403,
        )

    selected_path, dialog_error = organizer.pick_folder_dialog()
    if dialog_error:
        return jsonify({"ok": False, "error": dialog_error, "allow_manual": True}), 400

    if not selected_path:
        return jsonify({"ok": True, "cancelled": True})

    try:
        validated = organizer.validate_folder_path(selected_path)
        file_count = organizer.count_top_level_files(validated)
    except organizer.FolderValidationError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400

    folder_token = secrets.token_urlsafe(16)
    _update_user_state(
        folder_token=folder_token,
        folder_path=str(validated),
        folder_name=validated.name,
        file_count_hint=file_count,
        preview_token=None,
        preview_data=None,
        last_completion=None,
    )
    logger.info("User approved folder: %s (%d top-level files)", validated, file_count)

    return jsonify(
        {
            "ok": True,
            "cancelled": False,
            "folder_token": folder_token,
            "folder_name": validated.name,
            "folder_path": str(validated),
            "file_count_hint": file_count,
        }
    )


@app.route("/api/select-folder-manual", methods=["POST"])
def api_select_folder_manual():
    """Local-only fallback for typing or pasting an explicit local folder path."""
    if not _is_local_request():
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "Folder selection is only allowed directly from this computer.",
                }
            ),
            403,
        )

    payload = request.get_json(silent=True) or {}
    raw_path = payload.get("folder_path", "")

    try:
        validated = organizer.validate_folder_path(raw_path)
        file_count = organizer.count_top_level_files(validated)
    except organizer.FolderValidationError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400

    folder_token = secrets.token_urlsafe(16)
    _update_user_state(
        folder_token=folder_token,
        folder_path=str(validated),
        folder_name=validated.name,
        file_count_hint=file_count,
        preview_token=None,
        preview_data=None,
        last_completion=None,
    )
    logger.info("User manually approved folder: %s (%d top-level files)", validated, file_count)

    return jsonify(
        {
            "ok": True,
            "folder_token": folder_token,
            "folder_name": validated.name,
            "folder_path": str(validated),
            "file_count_hint": file_count,
        }
    )


@app.route("/api/scan", methods=["POST"])
def api_scan():
    """Scan the session's approved folder without moving files or creating folders."""
    state = _get_user_state()
    folder_path = state.get("folder_path")
    folder_token = state.get("folder_token")

    if not folder_path or not folder_token:
        return jsonify({"ok": False, "error": "Please select a folder before scanning."}), 400

    payload = request.get_json(silent=True) or {}
    req_token = payload.get("folder_token")
    if req_token and req_token != folder_token:
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "Your selected folder changed. Please select the folder again.",
                }
            ),
            400,
        )

    try:
        preview = organizer.scan_folder(folder_path)
    except organizer.FolderValidationError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except Exception as exc:
        logger.exception("Unexpected error scanning '%s': %s", folder_path, exc)
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "An unexpected error occurred while scanning the folder.",
                }
            ),
            500,
        )

    preview_token = secrets.token_urlsafe(18)
    _update_user_state(
        file_count_hint=preview["total_files"],
        preview_token=preview_token,
        preview_data=preview,
        last_completion=None,
    )

    return jsonify(
        {
            "ok": True,
            "preview_token": preview_token,
            "preview": preview,
            "empty": preview["total_files"] == 0,
        }
    )


@app.route("/api/preview-data", methods=["GET"])
def api_preview_data():
    state = _get_user_state()
    preview = state.get("preview_data")
    token = state.get("preview_token")
    if not preview or not token:
        return jsonify({"ok": False, "error": "No preview is currently available."}), 404
    return jsonify({"ok": True, "preview_token": token, "preview": preview})


@app.route("/api/cancel-preview", methods=["POST"])
def api_cancel_preview():
    _clear_preview_state()
    return jsonify({"ok": True, "message": "Preview cancelled. No files were moved."})


@app.route("/api/organize", methods=["POST"])
def api_organize():
    """
    Execute confirmed file organization using the stored preview snapshot.
    Requires BOTH a valid session preview_token AND explicit confirmed=true.
    """
    payload = request.get_json(silent=True) or {}
    confirmed = payload.get("confirmed") is True
    req_preview_token = payload.get("preview_token")

    if not confirmed:
        return (
            jsonify({"ok": False, "error": "Confirmation required. No files were moved."}),
            400,
        )

    state = _get_user_state()
    stored_token = state.get("preview_token")
    preview_data = state.get("preview_data")
    folder_path = state.get("folder_path")

    if not stored_token or not preview_data or not folder_path:
        return (
            jsonify({"ok": False, "error": "Please scan and preview your folder before organizing."}),
            400,
        )

    if req_preview_token != stored_token:
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "This preview has expired or was already used. Please scan again.",
                }
            ),
            409,
        )

    allowed_filenames = [item["filename"] for item in preview_data.get("items", [])]
    if not allowed_filenames:
        _clear_preview_state()
        return jsonify({"ok": False, "error": "No files were found in this folder to organize."}), 400

    _clear_preview_state()

    try:
        summary = organizer.organize_folder(folder_path, allowed_filenames=allowed_filenames)
        batch_id = database.record_batch(summary)
        summary["batch_id"] = batch_id
    except organizer.FolderValidationError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except Exception as exc:
        logger.exception("Unexpected error organizing '%s': %s", folder_path, exc)
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "Something went wrong while organizing files. Please check Activity History.",
                }
            ),
            500,
        )

    completion_view = {
        "batch_id": summary["batch_id"],
        "batch_code": summary["batch_code"],
        "folder_name": summary["folder_name"],
        "total_scanned": summary["total_scanned"],
        "organized_count": summary["organized_count"],
        "skipped_count": summary["skipped_count"],
        "failed_count": summary["failed_count"],
        "execution_time_ms": summary["execution_time_ms"],
        "category_summary": summary["category_summary"],
        "created_at": summary["created_at"],
    }
    _update_user_state(
        file_count_hint=organizer.count_top_level_files(folder_path)
        if Path(folder_path).exists()
        else 0,
        last_completion=completion_view,
    )

    return jsonify({"ok": True, "summary": completion_view})


@app.route("/api/activity", methods=["GET"])
def api_activity():
    search = request.args.get("search", "")
    category = request.args.get("category", "All")
    status = request.args.get("status", "All")
    try:
        limit = int(request.args.get("limit", 300))
    except ValueError:
        limit = 300

    records = database.get_history(
        search=search,
        category=category,
        status=status,
        limit=limit,
    )
    stats = database.get_stats()
    return jsonify({"ok": True, "records": records, "stats": stats})


@app.route("/api/stats", methods=["GET"])
def api_stats():
    return jsonify({"ok": True, "stats": database.get_stats()})


@app.route("/api/report", methods=["GET"])
def api_report():
    batch_id_raw = request.args.get("batch_id")
    batch_id: int | None = None
    if batch_id_raw:
        try:
            batch_id = int(batch_id_raw)
        except ValueError:
            return jsonify({"ok": False, "error": "Invalid report ID."}), 400

    records, summary = database.get_records_for_report(batch_id=batch_id)
    csv_bytes, filename = reports.generate_csv_report(records, summary=summary)

    return Response(
        csv_bytes,
        mimetype="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@app.errorhandler(404)
def handle_404(error):
    if request.path.startswith("/api/"):
        return jsonify({"ok": False, "error": "API endpoint not found."}), 404
    return redirect(url_for("index"))


@app.errorhandler(500)
def handle_500(error):
    logger.exception("Server error: %s", error)
    if request.path.startswith("/api/"):
        return jsonify({"ok": False, "error": "Internal server error."}), 500
    return (
        render_template(
            "index.html",
            active_page="home",
            session_state=_build_session_payload(),
            categories=organizer.ALL_CATEGORIES,
        ),
        500,
    )


if __name__ == "__main__":
    host = os.environ.get("NEXUS_HOST", "127.0.0.1")
    port = int(os.environ.get("NEXUS_PORT", "5000"))
    print(f"\n  NEXUS is running at http://{host}:{port}\n")
    app.run(host=host, port=port, debug=False, threaded=True)
