"""Unit tests for phone parsing, normalisation, validation, and deduplication."""

from tammi_adder.phones import (
    STATUS_DUPLICATE,
    STATUS_INVALID,
    SourceRowInput,
    canonical_vn_digits,
    digits_only,
    normalize_phone,
    prepare_phone_entries,
    split_raw_cell,
)


def test_normalize_standard_and_edge_cases():
    assert normalize_phone("0336689440").normalized == "0336689440"
    assert normalize_phone("0336689440").is_valid is True

    # +84 and 84 prefixes
    assert normalize_phone("+84977374629").normalized == "0977374629"
    assert normalize_phone("+84977374629").is_valid is True
    assert normalize_phone("84977374629").normalized == "0977374629"
    assert normalize_phone("84977374629").is_valid is True

    # Missing leading zero from Excel numeric format
    res_missing_zero = normalize_phone("348279972")
    assert res_missing_zero.is_valid is True
    assert res_missing_zero.normalized == "0348279972"

    # Whitespace and dots inside one number
    res_dots = normalize_phone(" 0336.689.440 ")
    assert res_dots.is_valid is True
    assert res_dots.normalized == "0336689440"
    assert normalize_phone("0336 689 440").normalized == "0336689440"

    # 9 digits starting with 0 -> INVALID (missing digit)
    res_bad = normalize_phone("038483593")
    assert res_bad.is_valid is False

    # Empty / garbage
    assert normalize_phone("").is_valid is False
    assert normalize_phone("abc").is_valid is False
    assert normalize_phone("+1234567890").is_valid is False


def test_split_raw_cell_multi_and_formatted():
    assert split_raw_cell("0352510866,0352410866") == ["0352510866", "0352410866"]
    assert split_raw_cell("0352510866; 0352410866 / 0977374629") == [
        "0352510866",
        "0352410866",
        "0977374629",
    ]
    assert split_raw_cell("0352510866\n0352410866") == ["0352510866", "0352410866"]
    assert split_raw_cell("0352510866 0352410866") == ["0352510866", "0352410866"]
    # Formatted single number with spaces must stay single token
    assert split_raw_cell("0336 689 440") == ["0336 689 440"]


def test_prepare_phone_entries_dedupe_start_row_and_invalid():
    rows = [
        SourceRowInput("Sheet1", 2, "1", "0336689440", "2026-01-01"),
        SourceRowInput("Sheet1", 3, "2", "0352510866,0352410866", "2026-01-02"),
        SourceRowInput("Sheet1", 4, "3", "352510866", "2026-01-03"),  # dup of row 3
        SourceRowInput("Sheet1", 5, "4", "038483593", "2026-01-04"),  # invalid
        SourceRowInput("Sheet1", 6, "5", "+84977374629", "2026-01-05"),
    ]
    summary = prepare_phone_entries(rows, start_row=3)
    assert summary.skipped_above_start == 1
    assert summary.total_rows == 4
    assert summary.multi_cell_splits == 1
    assert summary.valid_unique == 3
    assert summary.duplicates == 1
    assert summary.invalid == 1

    statuses = [(e.source_row, e.normalized_phone, e.status) for e in summary.entries]
    assert statuses == [
        (3, "0352510866", "PENDING"),
        (3, "0352410866", "PENDING"),
        (4, "0352510866", STATUS_DUPLICATE),
        (5, "038483593", STATUS_INVALID),
        (6, "0977374629", "PENDING"),
    ]
    assert "dòng 3" in summary.entries[2].note


def test_digits_only():
    assert digits_only("0336 689 440") == "0336689440"
    assert canonical_vn_digits("+84 354 662 774") == "0354662774"
    assert canonical_vn_digits("84354662774") == "0354662774"
    assert canonical_vn_digits("0354 662 774") == "0354662774"
