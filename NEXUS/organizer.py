"""
NEXUS File Automation Engine.

Handles safe folder validation, native local folder selection, file scanning,
extension-based categorization, duplicate-safe preview generation, and
confirmed file organization using Python standard libraries only.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

# Base directory of the NEXUS application (never allowed to be organized).
APP_ROOT = Path(__file__).resolve().parent
LOGS_DIR = APP_ROOT / "logs"
LOGS_DIR.mkdir(parents=True, exist_ok=True)

logger = logging.getLogger("nexus.organizer")
if not logger.handlers:
    handler = logging.FileHandler(LOGS_DIR / "nexus.log", encoding="utf-8")
    handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
    )
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)

# Official category definitions and destination folder names.
CATEGORY_RULES: dict[str, tuple[str, ...]] = {
    "Images": (".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp"),
    "Documents": (".pdf", ".doc", ".docx", ".txt", ".ppt", ".pptx"),
    "Spreadsheets": (".csv", ".xlsx", ".xls"),
    "Videos": (".mp4", ".mkv", ".avi", ".mov"),
    "Audio": (".mp3", ".wav", ".aac"),
    "Code": (".py", ".java", ".js", ".html", ".css", ".cpp"),
    "Archives": (".zip", ".rar", ".7z"),
}

ALL_CATEGORIES: tuple[str, ...] = tuple(CATEGORY_RULES.keys()) + ("Others",)

EXTENSION_TO_CATEGORY: dict[str, str] = {
    ext.lower(): category
    for category, extensions in CATEGORY_RULES.items()
    for ext in extensions
}


class FolderValidationError(ValueError):
    """Raised when a user-selected folder fails safety or existence checks."""


def _is_relative_to(path: Path, parent: Path) -> bool:
    """Return True if path equals parent or resides inside parent."""
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _protected_system_paths() -> list[Path]:
    """Return sensitive OS/system root paths that must never be organized."""
    protected: list[Path] = []
    if os.name == "nt":
        for env_var in ("SystemRoot", "WINDIR", "ProgramFiles", "ProgramFiles(x86)", "ProgramData"):
            value = os.environ.get(env_var)
            if value:
                protected.append(Path(value).resolve())
    else:
        for sys_path in ("/bin", "/boot", "/dev", "/etc", "/lib", "/proc", "/root", "/sbin", "/sys", "/usr"):
            protected.append(Path(sys_path))
    return protected


def validate_folder_path(raw_path: str | Path) -> Path:
    """
    Validate that the provided path is a safe, explicit local directory.

    Blocks invalid paths, files, missing directories, filesystem roots,
    system directories, and the NEXUS application source directory.
    """
    if raw_path is None or not str(raw_path).strip():
        raise FolderValidationError("Please select a valid folder first.")

    cleaned = str(raw_path).strip().strip('"').strip("'")
    try:
        candidate = Path(cleaned).expanduser().resolve()
    except (OSError, RuntimeError) as exc:
        raise FolderValidationError(f"The folder path could not be read: {exc}") from exc

    if not candidate.exists():
        raise FolderValidationError("The selected folder does not exist.")
    if not candidate.is_dir():
        raise FolderValidationError("The selected path is a file, not a folder.")

    # Block filesystem roots such as C:\ or /.
    if candidate == candidate.parent:
        raise FolderValidationError(
            "For your safety, NEXUS cannot organize an entire drive root. Please choose a specific folder."
        )

    # Never allow organizing the NEXUS application directory or a parent containing it.
    if _is_relative_to(candidate, APP_ROOT) or _is_relative_to(APP_ROOT, candidate):
        raise FolderValidationError(
            "For your safety, NEXUS cannot organize its own application folder."
        )

    # Block critical operating system directories.
    for protected in _protected_system_paths():
        if _is_relative_to(candidate, protected):
            raise FolderValidationError(
                "For your safety, NEXUS cannot organize protected system folders."
            )

    # Verify read access.
    try:
        next(candidate.iterdir(), None)
    except PermissionError as exc:
        raise FolderValidationError(
            "Permission denied. You do not have access to read this folder."
        ) from exc
    except OSError as exc:
        raise FolderValidationError(f"Unable to open this folder: {exc}") from exc

    return candidate


def categorize_file(file_path: Path) -> tuple[str, bool]:
    """
    Classify a file by its extension.

    Returns:
        (category_name, is_supported)
    """
    ext = file_path.suffix.lower()
    if ext in EXTENSION_TO_CATEGORY:
        return EXTENSION_TO_CATEGORY[ext], True
    return "Others", False


def format_file_size(size_bytes: int) -> str:
    """Return a clean human-readable file size string."""
    if size_bytes < 1024:
        return f"{size_bytes} B"
    for unit in ("KB", "MB", "GB", "TB"):
        size_bytes_f = size_bytes / 1024.0
        if size_bytes_f < 1024.0:
            return f"{size_bytes_f:.1f} {unit}"
        size_bytes /= 1024  # type: ignore[assignment]
    return f"{size_bytes:.1f} PB"


def get_unique_destination(
    dest_dir: Path,
    filename: str,
    reserved_names: set[str] | None = None,
) -> tuple[Path, bool]:
    """
    Compute a duplicate-safe destination path inside dest_dir.

    Never overwrites existing files. Appends _1, _2, ... before the extension
    when a name conflict exists either on disk or in reserved_names.

    Returns:
        (unique_path, was_renamed)
    """
    source_name = Path(filename)
    stem = source_name.stem
    suffix = source_name.suffix

    # Case-insensitive tracking on Windows for accurate collision avoidance.
    normalize = (lambda name: name.lower()) if os.name == "nt" else (lambda name: name)
    reserved = reserved_names if reserved_names is not None else set()

    def is_taken(name: str) -> bool:
        return (dest_dir / name).exists() or normalize(name) in reserved

    if not is_taken(filename):
        reserved.add(normalize(filename))
        return dest_dir / filename, False

    counter = 1
    while True:
        candidate_name = f"{stem}_{counter}{suffix}"
        if not is_taken(candidate_name):
            reserved.add(normalize(candidate_name))
            return dest_dir / candidate_name, True
        counter += 1


def pick_folder_dialog() -> tuple[str | None, str | None]:
    """
    Open a native local OS folder selection dialog using Tkinter.

    Runs inside a lightweight subprocess so Flask's worker threads never hit
    GUI main-thread restrictions on Windows or macOS.

    Returns:
        (selected_path_or_none, error_message_or_none)
    """
    script = (
        "import tkinter as tk\n"
        "from tkinter import filedialog\n"
        "root = tk.Tk()\n"
        "root.withdraw()\n"
        "try:\n"
        "    root.attributes('-topmost', True)\n"
        "except Exception:\n"
        "    pass\n"
        "path = filedialog.askdirectory(title='NEXUS — Select a Folder to Organize', mustexist=True)\n"
        "root.destroy()\n"
        "print(path or '', end='')\n"
    )
    try:
        completed = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
    except subprocess.TimeoutExpired:
        logger.warning("Native folder dialog timed out.")
        return None, "Folder selection timed out. Please try again."
    except OSError as exc:
        logger.error("Failed to launch native folder dialog: %s", exc)
        return None, "Unable to open the folder dialog on this system. You can enter a folder path instead."

    if completed.returncode != 0:
        err = (completed.stderr or "").strip()
        logger.error("Folder dialog exited with error: %s", err)
        return None, "The native folder dialog is unavailable here. You can enter a folder path instead."

    selected = (completed.stdout or "").strip()
    if not selected:
        return None, None  # User cancelled cleanly.
    return selected, None


def count_top_level_files(folder_path: str | Path) -> int:
    """Return a quick count of top-level regular files in a validated folder."""
    folder = validate_folder_path(folder_path)
    count = 0
    for item in folder.iterdir():
        try:
            if item.is_file() and not item.is_symlink():
                count += 1
        except OSError:
            continue
    return count


def scan_folder(folder_path: str | Path) -> dict[str, Any]:
    """
    Scan only the top-level files inside the explicitly selected folder and
    build a complete, non-destructive organization preview.

    No directories are created and no files are moved during this step.
    """
    folder = validate_folder_path(folder_path)
    scanned_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    items: list[dict[str, Any]] = []
    category_counts: Counter[str] = Counter()
    reserved_by_category: dict[str, set[str]] = {cat: set() for cat in ALL_CATEGORIES}
    supported_count = 0
    unknown_count = 0
    directories_ignored = 0
    symlinks_ignored = 0
    unreadable_count = 0

    try:
        entries = sorted(folder.iterdir(), key=lambda p: p.name.lower())
    except PermissionError as exc:
        raise FolderValidationError(
            "Permission denied while reading this folder."
        ) from exc
    except OSError as exc:
        raise FolderValidationError(f"Could not read folder contents: {exc}") from exc

    for entry in entries:
        try:
            if entry.is_symlink():
                symlinks_ignored += 1
                continue
            if entry.is_dir():
                directories_ignored += 1
                continue
            if not entry.is_file():
                continue
        except OSError:
            unreadable_count += 1
            continue

        category, is_supported = categorize_file(entry)
        dest_dir = folder / category
        proposed_path, will_rename = get_unique_destination(
            dest_dir, entry.name, reserved_by_category[category]
        )

        if is_supported:
            supported_count += 1
        else:
            unknown_count += 1
        category_counts[category] += 1

        try:
            file_size = format_file_size(entry.stat().st_size)
        except OSError:
            file_size = "—"

        items.append(
            {
                "filename": entry.name,
                "extension": entry.suffix.lower() or "None",
                "size": file_size,
                "category": category,
                "is_supported": is_supported,
                "original_relative": entry.name,
                "destination_relative": f"{category}/{proposed_path.name}",
                "final_filename": proposed_path.name,
                "will_rename": will_rename,
            }
        )

    ordered_counts = {
        cat: category_counts.get(cat, 0)
        for cat in ALL_CATEGORIES
        if category_counts.get(cat, 0) > 0
    }
    full_counts = {cat: category_counts.get(cat, 0) for cat in ALL_CATEGORIES}

    logger.info(
        "Scanned '%s': %d file(s) detected (%d supported, %d other, %d folders untouched).",
        folder,
        len(items),
        supported_count,
        unknown_count,
        directories_ignored,
    )

    return {
        "folder_name": folder.name,
        "folder_path": str(folder),
        "scanned_at": scanned_at,
        "total_files": len(items),
        "supported_files": supported_count,
        "unknown_files": unknown_count,
        "directories_ignored": directories_ignored,
        "symlinks_ignored": symlinks_ignored,
        "unreadable_files": unreadable_count,
        "category_counts": ordered_counts,
        "all_category_counts": full_counts,
        "categories_affected": len(ordered_counts),
        "duplicate_renames": sum(1 for item in items if item["will_rename"]),
        "items": items,
    }


def organize_folder(
    folder_path: str | Path,
    allowed_filenames: list[str] | None = None,
) -> dict[str, Any]:
    """
    Move top-level files from the explicitly selected folder into their
    categorized destination folders safely without overwriting or deleting.

    Directories and nested files are never processed.
    """
    folder = validate_folder_path(folder_path)
    started = time.perf_counter()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    batch_code = f"NX-{datetime.now().strftime('%Y%m%d-%H%M%S')}"

    if allowed_filenames is not None:
        candidate_names = allowed_filenames
    else:
        candidate_names = [
            p.name
            for p in sorted(folder.iterdir(), key=lambda x: x.name.lower())
            if p.is_file() and not p.is_symlink()
        ]

    organized_count = 0
    skipped_count = 0
    failed_count = 0
    records: list[dict[str, Any]] = []
    category_summary: Counter[str] = Counter()

    for raw_name in candidate_names:
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        # Guard against any path traversal inside a filename string.
        safe_name = Path(raw_name).name
        if safe_name != raw_name or safe_name in ("", ".", ".."):
            skipped_count += 1
            records.append(
                {
                    "filename": str(raw_name),
                    "final_filename": "",
                    "original_location": str(folder),
                    "destination_location": "",
                    "category": "Others",
                    "status": "Skipped",
                    "notes": "Unsafe or invalid filename skipped.",
                    "timestamp": timestamp,
                }
            )
            continue

        src_path = folder / safe_name

        # Confirm the file is still a regular top-level file inside the selected folder.
        try:
            if not src_path.exists():
                skipped_count += 1
                records.append(
                    {
                        "filename": safe_name,
                        "final_filename": "",
                        "original_location": str(src_path),
                        "destination_location": "",
                        "category": categorize_file(src_path)[0],
                        "status": "Skipped",
                        "notes": "File was moved or removed before organizing.",
                        "timestamp": timestamp,
                    }
                )
                continue

            if src_path.is_symlink() or not src_path.is_file():
                skipped_count += 1
                records.append(
                    {
                        "filename": safe_name,
                        "final_filename": "",
                        "original_location": str(src_path),
                        "destination_location": "",
                        "category": "Others",
                        "status": "Skipped",
                        "notes": "Only regular files are organized; folders and links are untouched.",
                        "timestamp": timestamp,
                    }
                )
                continue

            if src_path.resolve().parent != folder.resolve():
                skipped_count += 1
                records.append(
                    {
                        "filename": safe_name,
                        "final_filename": "",
                        "original_location": str(src_path),
                        "destination_location": "",
                        "category": "Others",
                        "status": "Skipped",
                        "notes": "Skipped file outside the selected folder.",
                        "timestamp": timestamp,
                    }
                )
                continue
        except OSError as exc:
            failed_count += 1
            records.append(
                {
                    "filename": safe_name,
                    "final_filename": "",
                    "original_location": str(src_path),
                    "destination_location": "",
                    "category": "Others",
                    "status": "Failed",
                    "notes": f"Could not inspect file: {exc}",
                    "timestamp": timestamp,
                }
            )
            logger.error("Inspect failed for '%s': %s", src_path, exc)
            continue

        category, _ = categorize_file(src_path)
        dest_dir = folder / category

        try:
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest_path, was_renamed = get_unique_destination(dest_dir, safe_name)

            # Final double-check to guarantee no overwrite can ever occur.
            if dest_path.exists():
                dest_path, was_renamed = get_unique_destination(dest_dir, safe_name)

            shutil.move(str(src_path), str(dest_path))

            organized_count += 1
            category_summary[category] += 1
            note = (
                f"Duplicate avoided: saved as {dest_path.name}"
                if was_renamed
                else f"Moved to {category}/"
            )
            records.append(
                {
                    "filename": safe_name,
                    "final_filename": dest_path.name,
                    "original_location": str(src_path),
                    "destination_location": str(dest_path),
                    "category": category,
                    "status": "Organized",
                    "notes": note,
                    "timestamp": timestamp,
                }
            )
        except PermissionError:
            failed_count += 1
            records.append(
                {
                    "filename": safe_name,
                    "final_filename": "",
                    "original_location": str(src_path),
                    "destination_location": str(dest_dir),
                    "category": category,
                    "status": "Failed",
                    "notes": "Permission denied or file is currently open in another app.",
                    "timestamp": timestamp,
                }
            )
            logger.error("Permission denied moving '%s'", src_path)
        except OSError as exc:
            failed_count += 1
            records.append(
                {
                    "filename": safe_name,
                    "final_filename": "",
                    "original_location": str(src_path),
                    "destination_location": str(dest_dir),
                    "category": category,
                    "status": "Failed",
                    "notes": f"Move failed: {exc}",
                    "timestamp": timestamp,
                }
            )
            logger.error("Failed moving '%s' -> '%s': %s", src_path, dest_dir, exc)

    execution_time_ms = round((time.perf_counter() - started) * 1000.0, 2)

    logger.info(
        "Batch %s completed for '%s' in %.2f ms: %d organized, %d skipped, %d failed.",
        batch_code,
        folder,
        execution_time_ms,
        organized_count,
        skipped_count,
        failed_count,
    )

    return {
        "batch_code": batch_code,
        "folder_name": folder.name,
        "folder_path": str(folder),
        "total_scanned": len(candidate_names),
        "organized_count": organized_count,
        "skipped_count": skipped_count,
        "failed_count": failed_count,
        "execution_time_ms": execution_time_ms,
        "category_summary": dict(category_summary),
        "created_at": now_str,
        "records": records,
    }
