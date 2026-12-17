"""Unit tests for Excel inspection, reading as text, and results export."""

from datetime import datetime

from openpyxl import Workbook, load_workbook

from tammi_adder.excel_io import (
    inspect_sheet,
    list_sheets,
    read_sheet_rows,
    split_local_datetime,
    write_results_workbook,
)


def _create_sample_workbook(path):
    wb = Workbook()
    ws1 = wb.active
    ws1.title = "Data 1"
    # "Đã quét" is column D on Data 1
    ws1.append(["STT", "SĐT", "Thời gian chia data", "Đã quét"])
    ws1.append([1, "0336689440", "2026-01-01", ""])
    ws1.append([2, 348279972, "2026-01-01", "15/50"])
    ws1.append([3, "0352510866,0352410866", "2026-01-02", ""])

    ws2 = wb.create_sheet("Data 2")
    # "Đã quét" is column E on Data 2 (different position!)
    ws2.append(["STT", "Ghi chú", "SĐT", "Thời gian chia data", "Đã quét"])
    ws2.append([1, "abc", "0977374629", "2026-01-03", "10/50"])
    ws2.append([2, "def", "0988111222", "2026-01-03", ""])
    wb.save(str(path))


def test_inspect_sheet_handles_different_column_positions_and_start_row(tmp_path):
    xlsx = tmp_path / "sample.xlsx"
    _create_sample_workbook(xlsx)

    sheets = list_sheets(xlsx)
    assert sheets == ["Data 1", "Data 2"]

    ins1 = inspect_sheet(xlsx, "Data 1")
    assert ins1.phone_col_idx == 1
    assert ins1.scanned_col_idx == 3
    # Row 3 has "15/50" in Đã quét -> suggest starting at row 4
    assert ins1.suggested_start_row == 4

    rows1 = read_sheet_rows(xlsx, "Data 1", ins1)
    assert [r.raw_phone for r in rows1] == ["0336689440", "348279972", "0352510866,0352410866"]

    ins2 = inspect_sheet(xlsx, "Data 2")
    assert ins2.phone_col_idx == 2
    assert ins2.scanned_col_idx == 4
    # Row 2 has "10/50" -> suggest row 3
    assert ins2.suggested_start_row == 3


def test_write_results_workbook_preserves_leading_zero_and_fallback(tmp_path):
    out_path = tmp_path / "Results_sample_Data_1_20261203_1400.xlsx"
    rows = [
        {
            "source_sheet": "Data 1",
            "source_row": 2,
            "stt": "1",
            "phone": "0336689440",
            "assigned_date": "2026-01-01",
            "status": "ADDED",
            "display_name": "Trinh Thi Sinh",
            "updated_at": "2026-12-03T07:00:00+00:00",
            "note": "",
        }
    ]
    written, fallback = write_results_workbook(rows, out_path)
    assert written == out_path
    assert fallback is False

    wb = load_workbook(str(written))
    ws = wb["Results"]
    assert ws.cell(row=1, column=8).value == "Ngày cập nhật"
    assert ws.cell(row=1, column=9).value == "Giờ cập nhật"
    assert ws.cell(row=1, column=10).value == "Ghi chú"

    phone_cell = ws.cell(row=2, column=4)
    assert phone_cell.value == "0336689440"
    assert phone_cell.number_format == "@"
    assert ws.cell(row=2, column=6).value == "Đã thêm"

    expected_local = datetime.fromisoformat("2026-12-03T07:00:00+00:00").astimezone()
    date_cell = ws.cell(row=2, column=8)
    time_cell = ws.cell(row=2, column=9)
    assert date_cell.value == expected_local.strftime("%d/%m/%Y")
    assert time_cell.value == expected_local.strftime("%H:%M:%S")
    assert date_cell.number_format == "@"
    assert time_cell.number_format == "@"
    wb.close()


def test_split_local_datetime_handles_utc_naive_and_blank():
    utc_str = "2026-12-03T18:24:08+00:00"
    expected = datetime.fromisoformat(utc_str).astimezone()
    assert split_local_datetime(utc_str) == (
        expected.strftime("%d/%m/%Y"),
        expected.strftime("%H:%M:%S"),
    )
    assert split_local_datetime("2026-12-04T01:24:08") == ("04/12/2026", "01:24:08")
    assert split_local_datetime("") == ("", "")
    assert split_local_datetime("invalid") == ("invalid", "")
