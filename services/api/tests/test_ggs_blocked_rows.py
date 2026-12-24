"""Test: แถวที่ถูกกันข้ามสาขาตอน sync — รัน sync จริงกับ DB โดยแทนเฉพาะการดึง Google Sheet.

ต้องต่อ DB ได้โดยตรง (DATABASE_URL หรือ DB_HOST) — ถ้าต่อไม่ได้จะ skip เช่นบน CI ที่ไม่ได้เปิด port ของ DB
"""
import asyncio
import uuid

import pytest
from sqlalchemy import text

from app.database import async_session, engine
from app.routers import ggs

BRANCH, OTHER = "B007", "B008"
URL = "https://docs.google.com/spreadsheets/d/test-blocked/edit"


def _row(name, date, session="เช้า"):
    return {"ชื่อผู้ปฏิบัติ": name, "วันที่ปฏิบัติ": date, "รอบการปฏิบัติ": session}


async def _sql(sql, **params):
    async with async_session() as db:
        result = await db.execute(text(sql), params)
        rows = result.all() if result.returns_rows else None
        await db.commit()
        return rows


def _run(scenario):
    async def main():
        try:
            try:
                await _sql("SELECT 1")
            except OSError as exc:
                pytest.skip(f"ต่อ DB โดยตรงไม่ได้: {exc}")
            await scenario()
        finally:
            await engine.dispose()

    asyncio.run(main())


@pytest.fixture
def sheet(monkeypatch):
    """เนื้อหา sheet ที่ sync จะอ่านได้ — แก้ list นี้ระหว่างรอบเพื่อจำลองสาขาแก้ sheet."""
    rows = []

    async def fake_fetch(_sheet_id):
        await asyncio.sleep(0)
        return list(rows)

    monkeypatch.setattr(ggs, "fetch_rows_with_hidden", fake_fetch)
    return rows


async def _sync():
    async with async_session() as db:
        return await ggs._sync_record_ind(URL, BRANCH, db, auto_approve=True)


async def _person():
    """คนที่ลงทะเบียนอยู่สาขาอื่น — ชื่อไม่ซ้ำใคร."""
    first = f"bl{uuid.uuid4().hex[:10]}"
    pid = (await _sql(
        "INSERT INTO participants (branch_id, first_name, last_name, privacy_accepted, status) "
        "VALUES (:b, :f, 'ทดสอบ', TRUE, 'approved') RETURNING id", b=OTHER, f=first,
    ))[0][0]
    return pid, f"{first} ทดสอบ"


async def _stored(pid):
    rows = await _sql(
        "SELECT date::text, minutes, missing_since IS NOT NULL FROM sync_blocked_rows "
        "WHERE registered_participant_id = :p ORDER BY date", p=pid,
    )
    return [tuple(r) for r in rows]


def test_row_gone_from_sheet_is_kept_and_marked(sheet):
    async def scenario():
        pid, name = await _person()
        sheet[:] = [_row(name, "2026-06-01"), _row(name, "2026-06-01", "เย็น"), _row(name, "2026-06-02")]
        await _sync()
        assert await _stored(pid) == [("2026-06-01", 10, False), ("2026-06-02", 5, False)]

        sheet[:] = [_row(name, "2026-06-02")]
        await _sync()
        assert await _stored(pid) == [("2026-06-01", 10, True), ("2026-06-02", 5, False)]

        since = "SELECT missing_since FROM sync_blocked_rows WHERE registered_participant_id = :p AND date = '2026-06-01'"
        first_missing = await _sql(since, p=pid)
        sheet.clear()
        await _sync()
        assert [r[2] for r in await _stored(pid)] == [True, True]
        assert await _sql(since, p=pid) == first_missing  # เวลาที่หายครั้งแรกต้องไม่ถูกเลื่อน

        sheet[:] = [_row(name, "2026-06-01")]  # กลับมา แต่เหลือรอบเดียว
        await _sync()
        assert await _stored(pid) == [("2026-06-01", 5, False), ("2026-06-02", 5, True)]

    _run(scenario)


def test_row_counted_after_branch_move_is_removed(sheet):
    async def scenario():
        pid, name = await _person()
        sheet[:] = [_row(name, "2026-06-01"), _row(name, "2026-06-02")]
        await _sync()
        await _sql("UPDATE participants SET branch_id = :b WHERE id = :p", b=BRANCH, p=pid)
        sheet[:] = [_row(name, "2026-06-01")]
        await _sync()
        # วันที่ 1 เข้า records แล้ว → ต้องไม่เหลือให้นับซ้ำ · วันที่ 2 หายจาก sheet โดยไม่เคยถูกนับ → เก็บไว้
        assert await _stored(pid) == [("2026-06-02", 5, True)]
        assert (await _sql("SELECT SUM(minutes) FROM records WHERE participant_id = :p", p=pid))[0][0] == 5

    _run(scenario)


def test_concurrent_syncs_do_not_collide(sheet):
    async def scenario():
        pid, name = await _person()
        sheet[:] = [_row(name, f"2026-06-{day:02d}") for day in range(1, 31)]
        results = await asyncio.gather(*(_sync() for _ in range(4)), return_exceptions=True)
        assert [r for r in results if isinstance(r, BaseException)] == []
        assert [(m, gone) for _, m, gone in await _stored(pid)] == [(5, False)] * 30

    _run(scenario)


def test_closing_report_separates_missing_rows(sheet, client):
    async def scenario():
        _, name = await _person()
        sheet[:] = [_row(name, "2026-06-01"), _row(name, "2026-06-02")]
        await _sync()
        sheet[:] = [_row(name, "2026-06-03")]
        await _sync()
        item = next(i for i in client.get("/api/closing/blocked").json()["items"] if i["name"] == name)
        assert (item["days"], item["minutes"], item["missing_days"], item["missing_minutes"]) == (1, 5, 2, 10)

    _run(scenario)
