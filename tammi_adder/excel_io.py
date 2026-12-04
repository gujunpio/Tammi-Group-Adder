"""Excel workbook inspection, phone row extraction, and results export."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook

from tammi_adder.phones import SourceRowInput
from tammi_adder.strings_vi import STATUS_LABELS


@dataclass(frozen=True)
class SheetInspection:
    """Metadata detected from an Excel sheet."""

    sheet_name: str
    headers: list[str]
    header_row: int
    phone_col_idx: int | None
    stt_col_idx: int | None
    assigned_date_col_idx: int | None
    scanned_col_idx: int | None
    suggested_start_row: int
    first_data_row: int


def normalize_header(value: Any) -> str:
    """Normalize a header cell to lowercase ASCII without Vietnamese diacritics."""
    if value is None:
        return ""
    text = str(value).strip().lower()
    # Replace Vietnamese đ/Đ before NFD decomposition.
    text = text.replace("đ", "d")
    decomposed = unicodedata.normalize("NFD", text)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return " ".join(stripped.split())


def cell_to_text(value: Any) -> str:
    """Convert an Excel cell value to text without dropping integer formatting."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return str(value)
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return str(value).strip()


def list_sheets(path: Path | str) -> list[str]:
    """Return sheet names of an Excel workbook (read-only)."""
    wb = load_workbook(filename=str(path), read_only=True, data_only=True)
    try:
        return list(wb.sheetnames)
    finally:
        wb.close()


def inspect_sheet(path: Path | str, sheet_name: str) -> SheetInspection:
    """Detect header columns and suggested start row for a sheet."""
    wb = load_workbook(filename=str(path), read_only=True, data_only=True)
    try:
        ws = wb[sheet_name]
        header_row = 1
        headers: list[str] = []
        phone_col: int | None = None
        stt_col: int | None = None
        assigned_col: int | None = None
        scanned_col: int | None = None

        # Scan the first 10 rows to find the header row (contains SĐT or STT).
        rows_iter = ws.iter_rows(min_row=1, values_only=True)
        preview_rows: list[tuple[int, tuple[Any, ...]]] = []
        for idx, row_vals in enumerate(rows_iter, start=1):
            preview_rows.append((idx, row_vals))
            norm_vals = [normalize_header(v) for v in row_vals]
            if any(v in ("sdt", "so dien thoai", "dien thoai") for v in norm_vals):
                header_row = idx
                headers = [cell_to_text(v) for v in row_vals]
                break
            if idx >= 10:
                break

        if not headers and preview_rows:
            header_row = preview_rows[0][0]
            headers = [cell_to_text(v) for v in preview_rows[0][1]]

        for col_idx, h in enumerate(headers):
            norm = normalize_header(h)
            if phone_col is None and norm in ("sdt", "so dien thoai", "dien thoai", "phone"):
                phone_col = col_idx
            elif stt_col is None and norm == "stt":
                stt_col = col_idx
            elif assigned_col is None and ("thoi gian" in norm or "chia data" in norm or "ngay" in norm):
                assigned_col = col_idx
            elif scanned_col is None and ("da quet" in norm or norm == "quet"):
                scanned_col = col_idx

        first_data_row = header_row + 1
        last_scanned_row: int | None = None

        if scanned_col is not None:
            # Check remaining rows (and any preview rows after header_row).
            for idx, row_vals in preview_rows:
                if idx <= header_row:
                    continue
                if scanned_col < len(row_vals) and cell_to_text(row_vals[scanned_col]):
                    last_scanned_row = idx
            start_scan = (preview_rows[-1][0] + 1) if preview_rows else first_data_row
            if start_scan <= header_row:
                start_scan = header_row + 1
            for idx, row_vals in enumerate(
                ws.iter_rows(min_row=start_scan, values_only=True),
                start=start_scan,
            ):
                if scanned_col < len(row_vals) and cell_to_text(row_vals[scanned_col]):
                    last_scanned_row = idx

        suggested_start = (last_scanned_row + 1) if last_scanned_row is not None else first_data_row
        return SheetInspection(
            sheet_name=sheet_name,
            headers=headers,
            header_row=header_row,
            phone_col_idx=phone_col,
            stt_col_idx=stt_col,
            assigned_date_col_idx=assigned_col,
            scanned_col_idx=scanned_col,
            suggested_start_row=suggested_start,
            first_data_row=first_data_row,
        )
    finally:
        wb.close()


def read_sheet_rows(
    path: Path | str,
    sheet_name: str,
    inspection: SheetInspection,
    phone_col_idx: int | None = None,
) -> list[SourceRowInput]:
    """Read all data rows from ``sheet_name`` without modifying the source workbook."""
    p_col = phone_col_idx if phone_col_idx is not None else inspection.phone_col_idx
    if p_col is None:
        raise ValueError(f"Phone column not found in sheet {sheet_name!r}")

    wb = load_workbook(filename=str(path), read_only=True, data_only=True)
    try:
        ws = wb[sheet_name]
        results: list[SourceRowInput] = []
        for row_num, row_vals in enumerate(
            ws.iter_rows(min_row=inspection.first_data_row, values_only=True),
            start=inspection.first_data_row,
        ):
            raw_phone = cell_to_text(row_vals[p_col]) if p_col < len(row_vals) else ""
            stt = (
                cell_to_text(row_vals[inspection.stt_col_idx])
                if inspection.stt_col_idx is not None and inspection.stt_col_idx < len(row_vals)
                else ""
            )
            assigned_date = (
                cell_to_text(row_vals[inspection.assigned_date_col_idx])
                if inspection.assigned_date_col_idx is not None
                and inspection.assigned_date_col_idx < len(row_vals)
                else ""
            )
            # Skip completely blank trailing rows.
            if not raw_phone and not stt and not assigned_date:
                continue
            results.append(
                SourceRowInput(
                    source_sheet=sheet_name,
                    source_row=row_num,
                    stt=stt,
                    raw_phone=raw_phone,
                    assigned_date=assigned_date,
                )
            )
        return results
    finally:
        wb.close()


def split_local_datetime(raw: object) -> tuple[str, str]:
    """Convert an ISO timestamp (or blank) into local (DD/MM/YYYY, HH:MM:SS)."""
    text = str(raw or "").strip()
    if not text:
        return "", ""
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return text, ""
    if dt.tzinfo is not None:
        dt = dt.astimezone()
    return dt.strftime("%d/%m/%Y"), dt.strftime("%H:%M:%S")


def default_results_path(input_path: Path | str, sheet_name: str, output_dir: Path | None = None) -> Path:
    """Build ``Results_<inputname>_<sheet>_<YYYYMMDD_HHMM>.xlsx``."""
    src = Path(input_path)
    target_dir = output_dir or src.parent
    safe_sheet = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in sheet_name).strip("_")
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    return target_dir / f"Results_{src.stem}_{safe_sheet}_{stamp}.xlsx"


def write_results_workbook(
    rows: list[dict[str, object]],
    target_path: Path | str,
) -> tuple[Path, bool]:
    """Write results to ``target_path``.

    If ``target_path`` is locked (e.g. open in Excel), falls back to ``_2``, ``_3``...
    Returns ``(actual_written_path, used_fallback)``.
    """
    wb = Workbook()
    ws = wb.active
    ws.title = "Results"

    headers = [
        "Sheet nguồn",
        "Dòng nguồn",
        "STT",
        "SĐT",
        "Thời gian chia data",
        "Trạng thái",
        "Tên hiển thị",
        "Ngày cập nhật",
        "Giờ cập nhật",
        "Ghi chú",
    ]
    ws.append(headers)

    for row in rows:
        status_code = str(row.get("status", ""))
        status_text = STATUS_LABELS.get(status_code, status_code)
        date_str, time_str = split_local_datetime(row.get("updated_at", ""))
        ws.append(
            [
                row.get("source_sheet", ""),
                row.get("source_row", ""),
                str(row.get("stt", "")),
                str(row.get("phone", "")),
                str(row.get("assigned_date", "")),
                status_text,
                str(row.get("display_name", "")),
                date_str,
                time_str,
                str(row.get("note", "")),
            ]
        )
        # Ensure phone, date, and time cells stay formatted as text in Excel.
        for col_idx in (4, 8, 9):
            ws.cell(row=ws.max_row, column=col_idx).number_format = "@"

    base = Path(target_path)
    base.parent.mkdir(parents=True, exist_ok=True)
    candidate = base
    suffix_idx = 2
    used_fallback = False

    while True:
        try:
            wb.save(str(candidate))
            return candidate, used_fallback
        except PermissionError:
            used_fallback = True
            candidate = base.with_name(f"{base.stem}_{suffix_idx}{base.suffix}")
            suffix_idx += 1
            if suffix_idx > 50:
                raise
