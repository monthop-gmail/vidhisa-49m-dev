"""Test: การเก็บแถวที่ถูกกันข้ามสาขา (_store_blocked_rows) กับ DB จริง.

ต้องต่อ DB ได้โดยตรง (DATABASE_URL หรือ DB_HOST) — ถ้าต่อไม่ได้จะ skip เช่นบน CI ที่ไม่ได้เปิด port ของ DB
"""
import asyncio
import csv
import io
import uuid
from datetime import date

import pytest
from sqlalchemy import text

from app.database import async_session, engine
from app.routers.ggs import _store_blocked_rows

BRANCH, OTHER = "B007", "B008"


async def _sql(sql, **params):
    async with async_session() as db:
        result = await db.execute(text(sql), params)
        rows = result.all() if result.returns_rows else None
        await db.commit()
        return rows


def _run(scenario):
    """รันกับชื่อที่ไม่ซ้ำใคร — ข้ามถ้าต่อ DB โดยตรงไม่ได้."""
    async def main():
        try:
            try:
                await _sql("SELECT 1")
            except OSError as exc:
                pytest.skip(f"ต่อ DB โดยตรงไม่ได้: {exc}")
            await scenario(f"bl{uuid.uuid4().hex[:10]}")
        finally:
            await engine.dispose()

    asyncio.run(main())


def _found(name, *days, rounds=1):
    """แถวที่ถูกกันในรอบ sync หนึ่ง — {(ชื่อ, วันที่): ข้อมูล}."""
    return {
        (name, date(2026, 6, day)): {
            "branch_id": BRANCH, "name_key": name, "first_name": name, "last_name": "ทดสอบ", "member_code": None,
            "date": date(2026, 6, day), "morning": 1, "afternoon": int(rounds > 1), "evening": 0,
            "minutes": rounds * 5, "registered_branch_id": OTHER, "registered_participant_id": None, "sheet_row": day,
        }
        for day in days
    }


async def _store(blocked, counted=()):
    async with async_session() as db:
        await _store_blocked_rows(db, BRANCH, blocked, set(counted))
        await db.commit()


async def _stored(name):
    rows = await _sql(
        "SELECT EXTRACT(DAY FROM date)::int, minutes, missing_since FROM sync_blocked_rows "
        "WHERE branch_id = :b AND name_key = :n ORDER BY date", b=BRANCH, n=name,
    )
    return {r[0]: (r[1], r[2]) for r in rows}


def test_row_gone_from_sheet_is_kept_and_marked():
    async def scenario(name):
        await _store(_found(name, 1, 2, rounds=2))
        assert await _stored(name) == {1: (10, None), 2: (10, None)}

        await _store(_found(name, 2, rounds=2))
        first = await _stored(name)
        assert first[1][0] == 10 and first[1][1] is not None
        assert first[2] == (10, None)

        await _store({})
        second = await _stored(name)
        assert second[1] == first[1]  # เวลาที่หายครั้งแรกต้องไม่ถูกเลื่อน
        assert second[2][1] is not None

        await _store(_found(name, 1))  # กลับมา แต่เหลือรอบเดียว
        third = await _stored(name)
        assert third[1] == (5, None)
        assert third[2] == second[2]

    _run(scenario)


def test_row_now_counted_is_removed():
    async def scenario(name):
        await _store(_found(name, 1, 2))
        await _store({}, counted=[(name, date(2026, 6, 1))])
        stored = await _stored(name)
        assert list(stored) == [2]
        assert stored[2][1] is not None

    _run(scenario)


def test_concurrent_rounds_do_not_collide():
    async def scenario(name):
        await asyncio.gather(*(_store(_found(name, *range(1, 31))) for _ in range(4)))
        assert await _stored(name) == {day: (5, None) for day in range(1, 31)}

    _run(scenario)


def test_closing_report_separates_missing_rows(client):
    async def scenario(name):
        await _store(_found(name, 1, 2))
        await _store(_found(name, 3))
        item = next(i for i in client.get("/api/closing/blocked").json()["items"] if i["name"].startswith(name))
        assert (item["days"], item["minutes"], item["missing_days"], item["missing_minutes"]) == (1, 5, 2, 10)

    _run(scenario)


def test_certificate_counts_blocked_rows_through_merge_but_not_missing(client):
    """ใบประกาศนับแถวที่ถูกกันที่ยังอยู่ใน sheet แม้รวมคนซ้ำแล้ว และไม่นับแถวที่หายจาก sheet."""
    def blocked_in_certificates(name):
        text_ = client.get("/api/closing/export/certificates").content.decode("utf-8-sig")
        return [int(r["blocked_minutes_included"]) for r in csv.DictReader(io.StringIO(text_)) if r["first_name"] == name]

    async def scenario(name):
        older, newer = [
            (await _sql(
                "INSERT INTO participants (branch_id, first_name, last_name, privacy_accepted, status) "
                "VALUES (:b, :n, 'ทดสอบ', TRUE, 'approved') RETURNING id", b=OTHER, n=name,
            ))[0][0]
            for _ in range(2)
        ]

        def rows(*days):
            return {k: {**v, "registered_participant_id": older} for k, v in _found(name, *days).items()}

        await _store(rows(1, 2))
        await _store(rows(3))
        assert sorted(blocked_in_certificates(name)) == [0, 5]

        merged = client.post("/api/closing/same-branch-merge", json={
            "participant_ids": [older, newer], "dry_run": False, "reference": "ทดสอบรวม",
        })
        assert merged.status_code == 200, merged.text
        assert merged.json()["merged_ids"] == [older]
        assert blocked_in_certificates(name) == [5]

        undo = client.post(f"/api/closing/actions/{merged.json()['action_id']}/undo", json={"reference": "ทดสอบย้อน"})
        assert undo.status_code == 200, undo.text
        owners = await _sql("SELECT DISTINCT registered_participant_id FROM sync_blocked_rows WHERE name_key = :n", n=name)
        assert [r[0] for r in owners] == [older]

    _run(scenario)
