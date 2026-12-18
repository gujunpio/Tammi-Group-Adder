"""Pure logic for parsing, normalising, validating, and deduplicating phone numbers."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

STATUS_VALID = "VALID"
STATUS_INVALID = "INVALID"
STATUS_DUPLICATE = "DUPLICATE"

_PRIMARY_SPLIT_RE = re.compile(r"[,;/\r\n\t]+")
_NON_DIGIT_RE = re.compile(r"\D+")


@dataclass(frozen=True)
class NormalizedPhone:
    """Result of normalising a single phone token."""

    raw: str
    normalized: str
    is_valid: bool
    reason: str = ""


@dataclass(frozen=True)
class SourceRowInput:
    """Raw row extracted from an input Excel sheet."""

    source_sheet: str
    source_row: int
    stt: str
    raw_phone: str
    assigned_date: str


@dataclass(frozen=True)
class ProcessedPhoneEntry:
    """A single token produced from an Excel row after normalisation & dedupe."""

    source_sheet: str
    source_row: int
    stt: str
    raw_phone: str
    normalized_phone: str
    assigned_date: str
    status: str  # "PENDING" | "INVALID" | "DUPLICATE"
    note: str = ""


@dataclass
class PhoneBatchSummary:
    """Aggregated counts produced when preparing a sheet for a job."""

    total_rows: int = 0
    valid_unique: int = 0
    invalid: int = 0
    duplicates: int = 0
    multi_cell_splits: int = 0
    skipped_above_start: int = 0
    entries: list[ProcessedPhoneEntry] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.entries is None:
            self.entries = []


def split_raw_cell(raw_value: str) -> list[str]:
    """Split a raw Excel cell that may contain one or several phone numbers.

    Splits on commas, semicolons, slashes, newlines, tabs, and also splits on
    whitespace when tokens look like separate numbers (rather than space-formatted
    digits of a single number like ``0336 689 440``).
    """
    text = raw_value.strip()
    if not text:
        return []

    tokens: list[str] = []
    for chunk in _PRIMARY_SPLIT_RE.split(text):
        chunk = chunk.strip()
        if not chunk:
            continue
        ws_parts = [p for p in chunk.split() if p]
        if len(ws_parts) <= 1:
            tokens.append(chunk)
            continue

        # Distinguish "0352510866 0352410866" (two numbers) from "0336 689 440" (one formatted number).
        digit_counts = [len(_NON_DIGIT_RE.sub("", p)) for p in ws_parts]
        if all(c >= 8 for c in digit_counts):
            tokens.extend(ws_parts)
        else:
            tokens.append(chunk)
    return tokens


def normalize_phone(token: str) -> NormalizedPhone:
    """Normalise and validate a single Vietnamese mobile phone token.

    Rules (Section 8.2):
    1. Strip everything except digits (and a leading '+').
    2. '+84xxxxxxxxx' / '84xxxxxxxxx' (11 digits starting with 84) -> '0' + 9 digits.
    3. 9 digits NOT starting with '0' (leading zero lost by Excel) -> prepend '0'.
    4. 10 digits starting with '0' -> valid.
    5. Anything else (e.g. 9 digits starting with '0') -> INVALID.
    """
    raw = token.strip()
    if not raw:
        return NormalizedPhone(raw=raw, normalized="", is_valid=False, reason="empty")

    has_leading_plus = raw.startswith("+")
    digits = _NON_DIGIT_RE.sub("", raw)
    if not digits:
        return NormalizedPhone(raw=raw, normalized="", is_valid=False, reason="no_digits")

    if has_leading_plus:
        if digits.startswith("84") and len(digits) == 11:
            candidate = "0" + digits[2:]
            return NormalizedPhone(raw=raw, normalized=candidate, is_valid=True)
        return NormalizedPhone(raw=raw, normalized="+" + digits, is_valid=False, reason="bad_plus_format")

    if digits.startswith("84") and len(digits) == 11:
        candidate = "0" + digits[2:]
        return NormalizedPhone(raw=raw, normalized=candidate, is_valid=True)

    if len(digits) == 9 and not digits.startswith("0"):
        candidate = "0" + digits
        return NormalizedPhone(raw=raw, normalized=candidate, is_valid=True)

    if len(digits) == 10 and digits.startswith("0"):
        return NormalizedPhone(raw=raw, normalized=digits, is_valid=True)

    return NormalizedPhone(raw=raw, normalized=digits, is_valid=False, reason="invalid_length_or_prefix")


def digits_only(text: str) -> str:
    """Return only ASCII digits from a UI string such as '0336 689 440'."""
    return _NON_DIGIT_RE.sub("", text)


def canonical_vn_digits(text: str) -> str:
    """Extract digits and normalize Vietnam +84/84 format to leading '0' (10 digits)."""
    digits = digits_only(text)
    if digits.startswith("84") and len(digits) == 11:
        return "0" + digits[2:]
    if digits.startswith("840") and len(digits) == 12:
        return "0" + digits[3:]
    return digits


_REASON_VI = {
    "empty": "ô trống",
    "no_digits": "không có chữ số",
    "bad_plus_format": "sai định dạng +84",
    "invalid_length_or_prefix": "sai độ dài hoặc đầu số",
}


def prepare_phone_entries(
    rows: Iterable[SourceRowInput],
    start_row: int = 1,
) -> PhoneBatchSummary:
    """Normalise and deduplicate rows from a sheet starting at ``start_row``.

    Rows with ``source_row < start_row`` are skipped without being added to
    ``entries``. Multi-number cells are split into separate entries.
    """
    summary = PhoneBatchSummary()
    seen_first_row: dict[str, int] = {}

    for row in rows:
        if row.source_row < start_row:
            summary.skipped_above_start += 1
            continue

        summary.total_rows += 1
        tokens = split_raw_cell(row.raw_phone)
        if len(tokens) > 1:
            summary.multi_cell_splits += 1

        if not tokens:
            summary.invalid += 1
            summary.entries.append(
                ProcessedPhoneEntry(
                    source_sheet=row.source_sheet,
                    source_row=row.source_row,
                    stt=row.stt,
                    raw_phone=row.raw_phone,
                    normalized_phone="",
                    assigned_date=row.assigned_date,
                    status=STATUS_INVALID,
                    note="Ô SĐT trống",
                )
            )
            continue

        for token in tokens:
            norm = normalize_phone(token)
            if not norm.is_valid:
                summary.invalid += 1
                reason_vi = _REASON_VI.get(norm.reason, norm.reason)
                summary.entries.append(
                    ProcessedPhoneEntry(
                        source_sheet=row.source_sheet,
                        source_row=row.source_row,
                        stt=row.stt,
                        raw_phone=token,
                        normalized_phone=norm.normalized,
                        assigned_date=row.assigned_date,
                        status=STATUS_INVALID,
                        note=f"SĐT không hợp lệ ({reason_vi})",
                    )
                )
                continue

            if norm.normalized in seen_first_row:
                first_row = seen_first_row[norm.normalized]
                summary.duplicates += 1
                summary.entries.append(
                    ProcessedPhoneEntry(
                        source_sheet=row.source_sheet,
                        source_row=row.source_row,
                        stt=row.stt,
                        raw_phone=token,
                        normalized_phone=norm.normalized,
                        assigned_date=row.assigned_date,
                        status=STATUS_DUPLICATE,
                        note=f"Trùng với dòng {first_row}",
                    )
                )
                continue

            seen_first_row[norm.normalized] = row.source_row
            summary.valid_unique += 1
            summary.entries.append(
                ProcessedPhoneEntry(
                    source_sheet=row.source_sheet,
                    source_row=row.source_row,
                    stt=row.stt,
                    raw_phone=token,
                    normalized_phone=norm.normalized,
                    assigned_date=row.assigned_date,
                    status="PENDING",
                )
            )

    return summary
