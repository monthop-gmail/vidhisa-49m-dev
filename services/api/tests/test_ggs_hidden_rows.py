"""Test: อ่านแถวที่ถูกซ่อนจากไฟล์ xlsx (สร้างไฟล์จริงในหน่วยความจำ ไม่เรียก Google)."""
import io
from datetime import datetime

from openpyxl import Workbook

from app.routers.ggs import parse_hidden_rows

HEADER = ["ประทับเวลา", "เลือกชื่อผู้ปฏิบัติ ", "วันที่ปฏิบัติ", "รอบการปฏิบัติ"]


def _xlsx(rows, hidden=(), first_tab_hidden=False):
    wb = Workbook()
    ws = wb.active
    if first_tab_hidden:
        ws.append(["tab ที่ซ่อน"])
        ws.row_dimensions[1].hidden = True
        ws.sheet_state = "hidden"
        ws = wb.create_sheet("ข้อมูล")
        wb.active = 1
    for r in rows:
        ws.append(r)
    for no in hidden:
        ws.row_dimensions[no].hidden = True
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _row(name, day):
    return [datetime(2026, 6, day, 20, 42), name, datetime(2026, 6, day), "เช้า 5 นาที"]


def test_no_hidden_rows_adds_nothing():
    assert parse_hidden_rows(_xlsx([HEADER, _row("ก", 1)])) == (False, [], [])


def test_only_hidden_rows_returned_with_iso_date():
    header_hidden, hidden, every = parse_hidden_rows(_xlsx([HEADER, _row("ก", 5), _row("ข", 6)], hidden=[2]))
    assert header_hidden is False
    assert hidden == [{
        "ประทับเวลา": "2026-06-05", "เลือกชื่อผู้ปฏิบัติ": "ก", "วันที่ปฏิบัติ": "2026-06-05", "รอบการปฏิบัติ": "เช้า 5 นาที",
    }]
    assert len(every) == 2


def test_hidden_header_still_used_as_labels():
    header_hidden, _, every = parse_hidden_rows(_xlsx([HEADER, _row("ก", 1), _row("ข", 2)], hidden=[1, 2]))
    assert header_hidden is True
    assert [r["เลือกชื่อผู้ปฏิบัติ"] for r in every] == ["ก", "ข"]


def test_blank_hidden_rows_and_hidden_tab_ignored():
    content = _xlsx([HEADER, _row("ก", 1), [], ["", " "]], hidden=[3, 4], first_tab_hidden=True)
    header_hidden, hidden, every = parse_hidden_rows(content)
    assert (header_hidden, hidden, len(every)) == (False, [], 1)


def test_ambiguous_pre_1900_text_date_dropped_but_normal_text_kept():
    rows = [HEADER, ["", "ก", "5/7/0069", "เช้า"], ["", "ข", "5/7/2026", "เช้า"]]
    _, hidden, _ = parse_hidden_rows(_xlsx(rows, hidden=[2, 3]))
    assert [r["วันที่ปฏิบัติ"] for r in hidden] == ["", "5/7/2026"]


def test_zero_padded_member_code_kept():
    wb = Workbook()
    ws = wb.active
    ws.append(["รหัส"])
    ws.append([58])
    ws["A2"].number_format = "000"
    ws.row_dimensions[2].hidden = True
    buf = io.BytesIO()
    wb.save(buf)
    assert parse_hidden_rows(buf.getvalue())[1] == [{"รหัส": "058"}]
