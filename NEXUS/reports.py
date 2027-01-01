"""
NEXUS CSV Report Generator.

Produces clean, Excel-friendly UTF-8 CSV automation reports containing full
file operation rows plus summary statistics (scanned, organized, skipped,
failed, category breakdown, and execution time).
"""

from __future__ import annotations

import csv
import io
from datetime import datetime
from typing import Any

REPORT_HEADERS = [
    "Filename",
    "Original Location",
    "Destination Location",
    "File Category",
    "Operation Status",
    "Date and Time",
    "Execution Time (ms)",
    "Notes",
]


def _sanitize_csv_cell(value: Any) -> str:
    """Prevent spreadsheet formula injection for untrusted filenames."""
    text = "" if value is None else str(value)
    if text and text[0] in ("=", "+", "-", "@"):
        return f"'{text}"
    return text


def generate_csv_report(
    records: list[dict[str, Any]],
    summary: dict[str, Any] | None = None,
) -> tuple[bytes, str]:
    """
    Build a CSV automation report in memory.

    Returns:
        (csv_bytes_utf8_bom, suggested_filename)
    """
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(REPORT_HEADERS)

    for rec in records:
        writer.writerow(
            [
                _sanitize_csv_cell(rec.get("filename", "")),
                _sanitize_csv_cell(rec.get("original_location", "")),
                _sanitize_csv_cell(rec.get("destination_location", "")),
                _sanitize_csv_cell(rec.get("category", "")),
                _sanitize_csv_cell(rec.get("status", "")),
                _sanitize_csv_cell(rec.get("timestamp", "")),
                _sanitize_csv_cell(rec.get("execution_time_ms", "")),
                _sanitize_csv_cell(rec.get("notes", "")),
            ]
        )

    if summary:
        writer.writerow([])
        writer.writerow(["SUMMARY REPORT"])
        writer.writerow(["Workspace", _sanitize_csv_cell(summary.get("folder_name", "—"))])
        writer.writerow(["Total Files Scanned", summary.get("total_scanned", 0)])
        writer.writerow(["Successfully Organized Files", summary.get("organized_count", 0)])
        writer.writerow(["Skipped Files", summary.get("skipped_count", 0)])
        writer.writerow(["Failed Operations", summary.get("failed_count", 0)])
        writer.writerow(["Execution Time (ms)", summary.get("execution_time_ms", 0.0)])

        categories = summary.get("categories") or {}
        if categories:
            cat_text = "; ".join(f"{k}: {v}" for k, v in categories.items())
        else:
            cat_text = "None"
        writer.writerow(["File Categories", cat_text])
        writer.writerow(["Report Generated At", datetime.now().strftime("%Y-%m-%d %H:%M:%S")])

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"NEXUS_Automation_Report_{timestamp}.csv"
    return buffer.getvalue().encode("utf-8-sig"), filename
