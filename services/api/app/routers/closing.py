"""Project closing API — ตรวจความพร้อมก่อนปิดโครงการ + สรุป/ส่งออกให้ทีมออกใบประกาศ.

ทุก endpoint ในไฟล์นี้ **อ่านอย่างเดียว** (การดำเนินการที่แก้ข้อมูลอยู่ใน closing_actions.py) และจำกัดเฉพาะ central admin
เพราะผลลัพธ์มีชื่อ-นามสกุลผู้เข้าร่วมทุกสาขา
"""

import csv
import io
import re
from collections import defaultdict
from datetime import date as date_type
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import require_central_admin
from app.config import DEADLINE, MAX_DAILY_MINUTES, START_DATE, TARGET_MINUTES
from app.database import get_db
from app.models import User
from app.routers.ggs import normalize_name_key

router = APIRouter()

# คำนำหน้าที่ตัดออกก่อนเทียบชื่อ — ตั้งใจให้แคบ (เฉพาะคำที่ไม่ชนกับต้นชื่อจริง)
_TITLE_RE = re.compile(
    r"^\s*(นางสาว|นาย|นาง|น\.ส\.?|นส\.|ด\s*\.?\s*ช\s*\.|ด\s*\.?\s*ญ\s*\.|เด็กชาย|เด็กหญิง|คุณ|mrs\.?|mr\.?|ms\.?|miss)\s*",
    re.IGNORECASE,
)
_INVISIBLE_RE = re.compile(r"[\u200b-\u200d\ufeff\u00a0]")
_SEPARATOR_RE = re.compile(r"[\s.\-]+")
_BLOCKED_RE = re.compile(r"^แถว \d+: '(.+)' ลงทะเบียนในสาขา (B\d+) แล้ว")
_MIN_KEY_LENGTH = 6
_MIN_SIMILAR_LENGTH = 8

# ปีที่กรอกผิดรูปแบบแต่แปลงได้ชัดเจน: พ.ศ. เต็ม (2569) · พ.ศ. 2 หลัก (69) · ค.ศ. 2 หลัก (26) → ปีของโครงการ
# ใช้ได้เพราะโครงการอยู่ในปีปฏิทินเดียว (START_DATE.year == DEADLINE.year)
# แปลงเฉพาะตอนอ่าน (ไม่แก้ records.date) — ถ้าแก้ค่าที่เก็บไว้ระหว่างที่ sync ยังทำงาน sync จะอ่านปีเดิมจาก sheet แล้วสร้างบันทึกซ้ำ
_YEAR = START_DATE.year
_WINDOW = {
    "start": START_DATE,
    "end": DEADLINE,
    "cap": MAX_DAILY_MINUTES,
    "y": _YEAR,
    "y_be": _YEAR + 543,
    "y_be2": (_YEAR + 543) % 100,
    "y_ce2": _YEAR % 100,
}


def _fixed(col: str) -> str:
    """SQL: วันที่หลังแปลงปีที่กรอกเป็น พ.ศ./2 หลัก ให้เป็นปีของโครงการ."""
    return (
        f"CASE WHEN EXTRACT(YEAR FROM {col}) IN (:y_be, :y_be2, :y_ce2) "
        f"THEN make_date(:y, EXTRACT(MONTH FROM {col})::int, EXTRACT(DAY FROM {col})::int) ELSE {col} END"
    )


_REC = f"(SELECT r0.*, {_fixed('r0.date')} AS fdate FROM records r0)"  # records + fdate (วันที่หลังแปลงปี)


def _q(sql: str) -> Any:
    """text() ที่แทน __REC__ (records + fdate) และ __XDATE__ (วันที่ของ sync_blocked_rows หลังแปลงปี)."""
    return text(
        sql.replace("__REC__", _REC).replace("__XDATE__", _fixed("x.date")).replace("__FD__", _fixed("r0.date"))
    )


def person_key(first_name: str | None, last_name: str | None) -> str:
    """คีย์เทียบ "คนเดียวกัน" จากชื่อ-นามสกุล.

    ต่อชื่อ+นามสกุลก่อนแล้วค่อยตัดคำนำหน้า — รองรับข้อมูลที่กรอกคำนำหน้าไว้ในช่องชื่อ
    (เช่น first_name='นาย', last_name='สมชาย ใจดี') และอักขระล่องหนจาก Google Form
    """
    raw = _INVISIBLE_RE.sub("", f"{first_name or ''}{last_name or ''}")
    return _SEPARATOR_RE.sub("", _TITLE_RE.sub("", raw)).lower()


def _iso(value: date_type | None) -> str | None:
    return value.isoformat() if value else None


# ─── ภาพรวม ───────────────────────────────────────────────────────────────────


@router.get("/closing/summary")
async def closing_summary(
    user: User = Depends(require_central_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """ภาพรวมโครงการ ณ ปัจจุบัน — ใช้วิธีนับเดียวกับ /stats/total (ทุกบันทึก approved)."""
    rec = (
        await db.execute(
            _q("""
        SELECT
          COALESCE(SUM(minutes), 0) AS total_minutes,
          COUNT(*) AS total_records,
          COALESCE(SUM(minutes) FILTER (WHERE type = 'individual'), 0) AS individual_minutes,
          COALESCE(SUM(minutes) FILTER (WHERE type = 'bulk' AND org_id LIKE '%-00'), 0) AS branch_bulk_minutes,
          COALESCE(SUM(minutes) FILTER (WHERE type = 'bulk' AND org_id NOT LIKE '%-00'), 0) AS external_minutes,
          COUNT(DISTINCT branch_id) AS branches_with_records,
          COUNT(DISTINCT org_id) FILTER (WHERE type = 'bulk' AND org_id NOT LIKE '%-00') AS external_orgs_with_records,
          COUNT(DISTINCT participant_id) AS participants_with_records,
          MAX(created_at) AS last_record_at
        FROM records WHERE status = 'approved'
    """)
        )
    ).one()
    other = (
        await db.execute(
            _q("""
        SELECT
          (SELECT COUNT(*) FROM branches) AS branches_total,
          (SELECT COUNT(*) FROM participants WHERE status = 'approved') AS participants_approved,
          (SELECT COUNT(*) FROM organizations
             WHERE status = 'approved' AND id NOT LIKE '%-00') AS external_orgs_approved
    """)
        )
    ).one()
    total = int(rec.total_minutes)
    return {
        "target_minutes": TARGET_MINUTES,
        "start_date": START_DATE.isoformat(),
        "deadline": DEADLINE.isoformat(),
        "total_minutes": total,
        "percent_of_target": round(total * 100 / TARGET_MINUTES, 1) if TARGET_MINUTES else None,
        "total_records": rec.total_records,
        "individual_minutes": int(rec.individual_minutes),
        "branch_bulk_minutes": int(rec.branch_bulk_minutes),
        "external_minutes": int(rec.external_minutes),
        "branches_total": other.branches_total,
        "branches_with_records": rec.branches_with_records,
        "external_orgs_approved": other.external_orgs_approved,
        "external_orgs_with_records": rec.external_orgs_with_records,
        "participants_approved": other.participants_approved,
        "participants_with_records": rec.participants_with_records,
        "last_record_at": rec.last_record_at.isoformat() if rec.last_record_at else None,
    }


# ─── ตรวจความพร้อม ────────────────────────────────────────────────────────────


async def _person_rows(db: AsyncSession) -> list[Any]:
    """participant (approved) ทุกคน พร้อมยอดรายบุคคลของตัวเอง."""
    rows = (
        await db.execute(
            _q("""
        SELECT p.id, p.branch_id, b.name AS branch_name, p.member_code, p.prefix,
               p.first_name, p.last_name,
               COALESCE(s.minutes, 0) AS minutes, COALESCE(s.days, 0) AS days,
               s.first_date, s.last_date
        FROM participants p
        JOIN branches b ON b.id = p.branch_id
        LEFT JOIN (
          SELECT participant_id, SUM(minutes) AS minutes, COUNT(DISTINCT date) AS days,
                 MIN(fdate) FILTER (WHERE fdate BETWEEN :start AND :end) AS first_date,
                 MAX(fdate) FILTER (WHERE fdate BETWEEN :start AND :end) AS last_date
          FROM __REC__ r WHERE status = 'approved' AND type = 'individual'
          GROUP BY participant_id
        ) s ON s.participant_id = p.id
        WHERE p.status = 'approved'
        ORDER BY p.branch_id, p.id
    """),
            _WINDOW,
        )
    ).all()
    return list(rows)


def _exact_buckets(rows: list[Any]) -> dict[str, list[Any]]:
    """จัด participant ตาม person_key (ข้ามคีย์ที่สั้นเกินจะเชื่อได้)."""
    buckets: dict[str, list[Any]] = defaultdict(list)
    for r in rows:
        key = person_key(r.first_name, r.last_name)
        if len(key) >= _MIN_KEY_LENGTH:
            buckets[key].append(r)
    return buckets


def _within_one_edit(a: str, b: str) -> bool:
    """True เมื่อ a กับ b ต่างกันพอดี 1 ตัวอักษร (แทนที่ / เพิ่ม / ขาด)."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    return a[i + 1 :] == b[i + 1 :] if len(a) == len(b) else a[i:] == b[i + 1 :]


def _similar_components(keys: list[str]) -> list[list[str]]:
    """กลุ่มของ person_key ที่สะกดต่างกัน 1 ตัวอักษร (ต่อกันเป็นทอดได้).

    ใช้ดัชนี "ลบทีละตัวอักษร": สองคำที่ต่างกัน 1 ตัวอักษรจะมีรูปที่ลบแล้วตรงกันอย่างน้อยหนึ่งรูป
    จึงไม่ต้องเทียบทุกคู่ · ข้ามคีย์สั้นและคีย์ที่มีตัวเลข (ชื่อชั่วคราวอย่าง 'ตัวเลือก 43' ต่างกันแค่เลข)
    """
    eligible = [k for k in keys if len(k) >= _MIN_SIMILAR_LENGTH and not any(ch.isdigit() for ch in k)]
    index: dict[str, list[str]] = defaultdict(list)
    for key in eligible:
        index[key].append(key)
        for pos in range(len(key)):
            index[key[:pos] + key[pos + 1 :]].append(key)

    parent = {k: k for k in eligible}

    def find(k: str) -> str:
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    for candidates in index.values():
        distinct = sorted(set(candidates))
        for a_pos, a in enumerate(distinct):
            for b in distinct[a_pos + 1 :]:
                if _within_one_edit(a, b):
                    parent[find(b)] = find(a)

    components: dict[str, list[str]] = defaultdict(list)
    for key in eligible:
        components[find(key)].append(key)
    return [sorted(c) for c in components.values() if len(c) > 1]


async def _duplicate_groups(db: AsyncSession, confidence: str = "exact") -> list[dict[str, Any]]:
    """กลุ่ม participant ที่น่าจะเป็นคนเดียวกัน พร้อมยอดถ้ารวม.

    confidence: 'exact' = ชื่อ-นามสกุลตรงกัน · 'similar' = สะกดต่างกัน 1 ตัวอักษร (ต้องให้สาขายืนยัน) · 'all'
    กลุ่ม similar รวมทุกรายการของคีย์ที่เกี่ยวข้อง จึงอาจมีรายการเดียวกับกลุ่ม exact ได้
    """
    buckets = _exact_buckets(await _person_rows(db))
    groups: dict[str, tuple[list[Any], str]] = {}
    if confidence in ("exact", "all"):
        groups.update({k: (v, "exact") for k, v in buckets.items() if len(v) > 1})
    if confidence in ("similar", "all"):
        for component in _similar_components(list(buckets)):
            members = [r for key in component for r in buckets[key]]
            groups["~" + component[0]] = (members, "similar")
    if not groups:
        return []

    pid_to_key = {r.id: k for k, (members, _confidence) in groups.items() for r in members}
    day_rows = (
        await db.execute(
            _q("""
        SELECT participant_id, fdate AS date, SUM(minutes) AS minutes
        FROM __REC__ r
        WHERE status = 'approved' AND type = 'individual' AND participant_id = ANY(:ids)
        GROUP BY participant_id, fdate
    """),
            {**_WINDOW, "ids": list(pid_to_key)},
        )
    ).all()
    per_day: dict[str, dict[date_type, list[int]]] = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for d in day_rows:
        cell = per_day[pid_to_key[d.participant_id]][d.date]
        cell[0] += int(d.minutes)
        cell[1] += 1

    link_of = dict(
        (
            await db.execute(
                _q(
                    "SELECT participant_id, group_key FROM person_links WHERE cancelled_at IS NULL AND participant_id = ANY(:ids)"
                ),
                {"ids": list(pid_to_key)},
            )
        ).all()
    )

    out = []
    for key, (members, confidence) in groups.items():
        days = per_day.get(key, {})
        branch_ids = sorted({m.branch_id for m in members})
        out.append(
            {
                "key": key,
                "confidence": confidence,
                "scope": "cross_branch" if len(branch_ids) > 1 else "same_branch",
                "branch_ids": branch_ids,
                "combined_minutes": sum(int(m.minutes) for m in members),
                "combined_minutes_capped": sum(min(v[0], MAX_DAILY_MINUTES) for v in days.values()),
                "combined_days": len(days),
                "overlap_days": sum(1 for v in days.values() if v[1] > 1),
                # จับคู่ครบทั้งกลุ่มแล้ว (ทุกรายการอยู่กลุ่มจับคู่เดียวกัน) → รหัสกลุ่ม, ไม่ครบ → None
                "link_group_key": (
                    link_of.get(members[0].id) if len({link_of.get(m.id) for m in members}) == 1 else None
                ),
                # รวมในสาขาได้เมื่ออยู่สาขาเดียวกันและชื่อตรงกันตามวิธีที่ sync เทียบ
                "mergeable": len(branch_ids) == 1
                and len({normalize_name_key(m.first_name or "", m.last_name or "") for m in members}) == 1,
                "members": [
                    {
                        "participant_id": m.id,
                        "branch_id": m.branch_id,
                        "branch_name": m.branch_name,
                        "member_code": m.member_code,
                        "prefix": m.prefix,
                        "first_name": (m.first_name or "").strip(),
                        "last_name": (m.last_name or "").strip(),
                        "minutes": int(m.minutes),
                        "days": int(m.days),
                        "first_date": _iso(m.first_date),
                        "last_date": _iso(m.last_date),
                        "link_group_key": link_of.get(m.id),
                    }
                    for m in members
                ],
            }
        )
    out.sort(key=lambda g: (g["confidence"] != "exact", g["scope"] != "cross_branch", g["key"]))
    return out


async def _blocked_rows_from_logs(db: AsyncSession) -> dict[str, Any]:
    """แถวใน Google Sheet ที่ sync ไม่นับเพราะชื่อลงทะเบียนอยู่สาขาอื่น (จาก sync log ล่าสุดรายสาขา).

    sync log เก็บ error ไว้สูงสุด 100 รายการต่อรอบ — สาขาที่ error เกินจะได้รายการไม่ครบ
    (รายงานไว้ใน truncated_branches)
    """
    logs = (
        await db.execute(
            _q("""
        SELECT DISTINCT ON (l.branch_id) l.branch_id, b.name AS branch_name,
               l.started_at, l.error_count, l.errors
        FROM sync_logs l JOIN branches b ON b.id = l.branch_id
        WHERE l.sync_type = 'record_ind' AND l.branch_id IS NOT NULL
        ORDER BY l.branch_id, l.started_at DESC
    """)
        )
    ).all()
    branch_names = dict((await db.execute(_q("SELECT id, name FROM branches"))).all())

    items: dict[tuple[str, str, str], dict[str, Any]] = {}
    truncated = []
    for log in logs:
        errors = log.errors if isinstance(log.errors, list) else []
        if (log.error_count or 0) > len(errors):
            truncated.append({"branch_id": log.branch_id, "error_count": log.error_count, "stored": len(errors)})
        for err in errors:
            m = _BLOCKED_RE.match(err) if isinstance(err, str) else None
            if not m:
                continue
            name, registered = m.group(1).strip(), m.group(2)
            item = items.setdefault(
                (log.branch_id, name, registered),
                {
                    "name": name,
                    "sheet_branch_id": log.branch_id,
                    "sheet_branch_name": log.branch_name,
                    "registered_branch_id": registered,
                    "registered_branch_name": branch_names.get(registered),
                    "blocked_rows": 0,
                    "days": None,
                    "minutes": None,
                    "first_date": None,
                    "last_date": None,
                    "registered_minutes": None,
                    "synced_at": log.started_at.isoformat() if log.started_at else None,
                    "missing_days": None,
                    "missing_minutes": None,
                },
            )
            item["blocked_rows"] += 1
    return {
        "source": "sync_log",
        "items": sorted(items.values(), key=lambda i: (i["name"], i["sheet_branch_id"])),
        "truncated_branches": truncated,
    }


async def _blocked_rows(db: AsyncSession) -> dict[str, Any]:
    """คนที่กรอกใน sheet ของสาขาหนึ่งแต่ sync ไม่นับ เพราะชื่อลงทะเบียนอยู่อีกสาขา.

    อ่านจากตาราง sync_blocked_rows (ครบทุกแถว มีจำนวนวันและนาที) ·
    days/minutes นับเฉพาะแถวที่ยังอยู่ใน sheet · แถวที่หายจาก sheet แล้วแยกไว้ใน missing_days/missing_minutes ·
    ถ้าตารางยังว่าง (ยังไม่มีรอบ sync หลังติดตั้ง) ถอยไปอ่านจาก sync log ซึ่งได้แค่จำนวนแถวและอาจไม่ครบ
    """
    rows = (
        await db.execute(
            _q("""
        SELECT x.branch_id, sb.name AS sheet_branch_name, x.name_key,
               MAX(x.first_name) AS first_name, MAX(x.last_name) AS last_name,
               x.registered_branch_id, rb.name AS registered_branch_name,
               MAX(x.registered_participant_id) AS registered_participant_id,
               COUNT(*) AS days, SUM(x.minutes) AS minutes,
               MIN(__XDATE__) AS first_date, MAX(__XDATE__) AS last_date, MAX(x.last_seen_at) AS synced_at,
               (SELECT COALESCE(SUM(r.minutes), 0) FROM records r
                 WHERE r.participant_id = MAX(x.registered_participant_id)
                   AND r.status = 'approved' AND r.type = 'individual') AS registered_minutes,
               COUNT(*) FILTER (WHERE x.missing_since IS NOT NULL) AS missing_days,
               COALESCE(SUM(x.minutes) FILTER (WHERE x.missing_since IS NOT NULL), 0) AS missing_minutes
        FROM sync_blocked_rows x
        JOIN branches sb ON sb.id = x.branch_id
        LEFT JOIN branches rb ON rb.id = x.registered_branch_id
        GROUP BY x.branch_id, sb.name, x.name_key, x.registered_branch_id, rb.name
        ORDER BY first_name, last_name, x.branch_id
    """),
            _WINDOW,
        )
    ).all()
    if not rows:
        return await _blocked_rows_from_logs(db)
    return {
        "source": "table",
        "items": [
            {
                "name": f"{r.first_name} {r.last_name}".strip(),
                "sheet_branch_id": r.branch_id,
                "sheet_branch_name": r.sheet_branch_name,
                "registered_branch_id": r.registered_branch_id,
                "registered_branch_name": r.registered_branch_name,
                "blocked_rows": r.days - r.missing_days,
                "days": r.days - r.missing_days,
                "minutes": int(r.minutes - r.missing_minutes),
                "first_date": _iso(r.first_date),
                "last_date": _iso(r.last_date),
                "registered_minutes": int(r.registered_minutes),
                "synced_at": r.synced_at.isoformat() if r.synced_at else None,
                "missing_days": r.missing_days,
                "missing_minutes": int(r.missing_minutes),
            }
            for r in rows
        ],
        "truncated_branches": [],
    }


@router.get("/closing/readiness")
async def closing_readiness(
    user: User = Depends(require_central_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """รายการตรวจก่อนปิดโครงการ — แต่ละข้อบอกจำนวนและนาทีที่เกี่ยวข้อง."""
    c = (
        await db.execute(
            _q("""
        WITH rec AS MATERIALIZED (
          SELECT r0.participant_id, r0.date, r0.minutes, r0.type, r0.status, __FD__ AS fdate
          FROM records r0 WHERE r0.status = 'approved'
        ),
        ind_day AS (
          SELECT participant_id, fdate AS date, SUM(minutes) AS m, COUNT(*) AS n
          FROM rec r WHERE status = 'approved' AND type = 'individual'
          GROUP BY participant_id, fdate
        ),
        ind_dup AS (
          -- ซ้ำจริง = คน+วัน+นาทีเดียวกันมากกว่า 1 ใบ "ในวันที่ยอดรวมเกินเพดาน"
          -- (หลายใบ 5 นาทีในวันที่ไม่เกินเพดานคือคนละรอบ เช้า/กลางวัน/เย็น ไม่ใช่ซ้ำ)
          SELECT g.minutes, g.n FROM (
            SELECT participant_id, fdate, minutes, COUNT(*) AS n
            FROM rec r WHERE status = 'approved' AND type = 'individual'
            GROUP BY participant_id, fdate, minutes HAVING COUNT(*) > 1
          ) g JOIN ind_day d ON d.participant_id = g.participant_id AND d.date = g.fdate
          WHERE d.m > :cap
        ),
        bulk_dup AS (
          SELECT minutes, COUNT(*) AS n
          FROM records WHERE status = 'approved' AND type = 'bulk'
          GROUP BY org_id, date, minutes, participant_count HAVING COUNT(*) > 1
        ),
        last_sync AS (
          SELECT DISTINCT ON (branch_id) branch_id, status
          FROM sync_logs WHERE sync_type = 'record_ind' AND branch_id IS NOT NULL
          ORDER BY branch_id, started_at DESC
        )
        SELECT
          (SELECT COUNT(*) FROM records WHERE status = 'pending') AS pending_n,
          (SELECT COALESCE(SUM(minutes), 0) FROM records WHERE status = 'pending') AS pending_m,
          (SELECT COUNT(*) FROM rec r
             WHERE status = 'approved' AND fdate NOT BETWEEN :start AND :end) AS out_n,
          (SELECT COALESCE(SUM(minutes), 0) FROM rec r
             WHERE status = 'approved' AND fdate NOT BETWEEN :start AND :end) AS out_m,
          (SELECT COUNT(*) FROM rec r
             WHERE status = 'approved' AND fdate <> date AND fdate BETWEEN :start AND :end) AS yearfix_n,
          (SELECT COALESCE(SUM(minutes), 0) FROM rec r
             WHERE status = 'approved' AND fdate <> date AND fdate BETWEEN :start AND :end) AS yearfix_m,
          (SELECT COUNT(*) FROM records
             WHERE status = 'approved' AND date BETWEEN :start AND :end AND date > CURRENT_DATE) AS future_n,
          (SELECT COALESCE(SUM(minutes), 0) FROM records
             WHERE status = 'approved' AND date BETWEEN :start AND :end AND date > CURRENT_DATE) AS future_m,
          (SELECT COUNT(*) FROM ind_day WHERE m > :cap) AS over_n,
          (SELECT COALESCE(SUM(m - :cap), 0) FROM ind_day WHERE m > :cap) AS over_m,
          (SELECT COALESCE(SUM(n - 1), 0) FROM ind_dup) AS ind_dup_n,
          (SELECT COALESCE(SUM(minutes * (n - 1)), 0) FROM ind_dup) AS ind_dup_m,
          (SELECT COALESCE(SUM(n - 1), 0) FROM bulk_dup) AS bulk_dup_n,
          (SELECT COALESCE(SUM(minutes * (n - 1)), 0) FROM bulk_dup) AS bulk_dup_m,
          (SELECT COUNT(*) FROM records r JOIN organizations o ON o.id = r.org_id
             WHERE r.status = 'approved' AND r.type = 'bulk'
               AND o.max_participants IS NOT NULL AND r.participant_count > o.max_participants) AS overcap_n,
          (SELECT COALESCE(SUM(r.minutes), 0) FROM records r JOIN organizations o ON o.id = r.org_id
             WHERE r.status = 'approved' AND r.type = 'bulk'
               AND o.max_participants IS NOT NULL AND r.participant_count > o.max_participants) AS overcap_m,
          (SELECT COUNT(*) FROM participants p
             WHERE p.status = 'approved'
               AND NOT EXISTS (SELECT 1 FROM records r
                               WHERE r.participant_id = p.id AND r.status = 'approved')) AS norec_n,
          (SELECT COUNT(*) FROM participants
             WHERE status = 'approved'
               AND (first_name LIKE 'ตัวเลือก%'
                    OR COALESCE(first_name, '') || COALESCE(last_name, '') !~ '[^0-9 ./-]')
          ) AS badname_n,
          (SELECT COUNT(*) FROM last_sync WHERE status = 'error') AS syncerr_n
    """),
            _WINDOW,
        )
    ).one()

    groups = await _duplicate_groups(db)
    cross = [g for g in groups if g["scope"] == "cross_branch"]
    same = [g for g in groups if g["scope"] == "same_branch"]
    similar = await _duplicate_groups(db, "similar")
    blocked = await _blocked_rows(db)

    def check(key: str, label: str, count: int, minutes: int | None, severity: str, hint: str) -> dict[str, Any]:
        return {
            "key": key,
            "label": label,
            "count": int(count),
            "minutes": int(minutes) if minutes is not None else None,
            "severity": severity if count else "ok",
            "hint": hint,
        }

    checks = [
        check("pending_records", "บันทึกรออนุมัติ", c.pending_n, c.pending_m, "blocker", "ต้องอนุมัติหรือปฏิเสธให้หมดก่อนปิด"),
        check(
            "year_as_buddhist_era",
            "กรอกปีเป็น พ.ศ. หรือ 2 หลัก (แปลงให้อัตโนมัติ)",
            c.yearfix_n,
            c.yearfix_m,
            "info",
            f"ปี {_YEAR + 543} / {(_YEAR + 543) % 100} / {_YEAR % 100} ถูกอ่านเป็น {_YEAR} ตอนคิดใบประกาศ — ค่าที่เก็บไว้ไม่ถูกแก้",
        ),
        check(
            "out_of_window_dates",
            "วันที่อยู่นอกช่วงโครงการ (แปลงอัตโนมัติไม่ได้)",
            c.out_n,
            c.out_m,
            "warning",
            "ปีพิมพ์ผิดแบบอื่น — ต้องแก้ทีละใบ ดูรายการจากไฟล์ date_issues",
        ),
        check("future_dates", "วันที่ล่วงหน้า (ยังไม่ถึง)", c.future_n, c.future_m, "warning", "บันทึกที่ลงวันที่หลังวันนี้"),
        check(
            "over_daily_cap",
            f"รายบุคคลเกิน {MAX_DAILY_MINUTES} นาที/วัน (คน-วัน)",
            c.over_n,
            c.over_m,
            "warning",
            "นาทีที่แสดงคือส่วนที่เกินเพดาน",
        ),
        check(
            "duplicate_individual_records",
            "บันทึกรายบุคคลซ้ำ ในวันที่เกินเพดาน (ใบที่เกินมา)",
            c.ind_dup_n,
            c.ind_dup_m,
            "warning",
            "คน+วัน+นาทีเดียวกันมากกว่า 1 ใบ — ยังนับอยู่ในยอดรวม แต่ถูกตัดด้วยเพดานตอนคิดใบประกาศ",
        ),
        check(
            "duplicate_bulk_records",
            "บันทึกรายกลุ่มซ้ำ (หน่วยงาน+วัน+จำนวนเดียวกัน)",
            c.bulk_dup_n,
            c.bulk_dup_m,
            "warning",
            "นับเฉพาะแถวที่เกินมา",
        ),
        check(
            "bulk_over_registered",
            "บันทึกรายกลุ่มที่จำนวนคนเกินที่ลงทะเบียน",
            c.overcap_n,
            c.overcap_m,
            "warning",
            "ตรวจกับหน่วยงานว่าจำนวนคนถูกต้อง",
        ),
        check(
            "duplicate_people_cross_branch",
            "ชื่อ-สกุลเดียวกันอยู่มากกว่า 1 สาขา (กลุ่ม)",
            len(cross),
            sum(g["combined_minutes"] for g in cross),
            "decision",
            "ต้องขออนุมัติว่าจะรวมข้อมูลหรือไม่",
        ),
        check(
            "duplicate_people_same_branch",
            "ชื่อ-สกุลซ้ำในสาขาเดียวกัน (กลุ่ม)",
            len(same),
            sum(g["combined_minutes"] for g in same),
            "decision",
            "ถ้าไม่รวมจะได้ใบประกาศซ้ำ",
        ),
        check(
            "similar_names",
            "ชื่อ-สกุลสะกดต่างกัน 1 ตัวอักษร (กลุ่ม)",
            len(similar),
            sum(g["combined_minutes"] for g in similar),
            "decision",
            "อาจเป็นคนเดียวกัน — ต้องให้สาขายืนยันก่อนรวม",
        ),
        check(
            "blocked_cross_branch",
            "ถูกกันตอน sync เพราะชื่ออยู่สาขาอื่น (คน-สาขา)",
            len(blocked["items"]),
            sum(i["minutes"] for i in blocked["items"]) if blocked["source"] == "table" else None,
            "decision",
            "นาทีของแถวเหล่านี้ไม่อยู่ในยอดรวม",
        ),
        check("participants_without_records", "ผู้ร่วมที่ไม่มีบันทึกเลย", c.norec_n, None, "info", "จะไม่มีข้อมูลออกใบประกาศ"),
        check("placeholder_names", "ชื่อที่ไม่ใช่ชื่อคน", c.badname_n, None, "warning", "เช่น 'ตัวเลือก 43' หรือเป็นตัวเลขล้วน"),
        check(
            "sync_failing_branches",
            "สาขาที่ sync Google Sheet ไม่ผ่าน",
            c.syncerr_n,
            None,
            "warning",
            "ดูสาเหตุที่เมนู Sync Logs",
        ),
    ]
    return {
        "start_date": START_DATE.isoformat(),
        "deadline": DEADLINE.isoformat(),
        "ready": not any(ch["severity"] == "blocker" for ch in checks),
        "checks": checks,
    }


# ─── คนซ้ำ ────────────────────────────────────────────────────────────────────


@router.get("/closing/duplicates")
async def closing_duplicates(
    scope: str = "all",
    confidence: str = "exact",
    user: User = Depends(require_central_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """กลุ่มคนที่น่าจะเป็นคนเดียวกัน.

    scope: all | cross_branch | same_branch · confidence: exact (ค่าเริ่มต้น) | similar | all
    """
    if scope not in ("all", "cross_branch", "same_branch"):
        raise HTTPException(
            status_code=400,
            detail={"error": "INVALID_SCOPE", "message": "scope ต้องเป็น all, cross_branch หรือ same_branch"},
        )
    if confidence not in ("exact", "similar", "all"):
        raise HTTPException(
            status_code=400,
            detail={"error": "INVALID_CONFIDENCE", "message": "confidence ต้องเป็น exact, similar หรือ all"},
        )
    groups = await _duplicate_groups(db, confidence)
    if scope != "all":
        groups = [g for g in groups if g["scope"] == scope]
    return {"daily_cap": MAX_DAILY_MINUTES, "count": len(groups), "groups": groups}


async def _branch_impact(db: AsyncSession) -> list[dict[str, Any]]:
    """สรุปรายสาขา: มีคน/นาทีเท่าไรที่เกี่ยวกับการรวมคนซ้ำและแถวที่ถูกกัน.

    เป็นยอด "ที่เกี่ยวข้อง" ไม่ใช่ยอดที่จะย้าย — ยังไม่มีข้อตกลงว่าเมื่อรวมแล้วนาทีจะไปอยู่สาขาใด
    """
    names = dict((await db.execute(_q("SELECT id, name FROM branches"))).all())
    zero = {
        "cross_branch_people": 0,
        "cross_branch_minutes": 0,
        "similar_people": 0,
        "similar_minutes": 0,
        "same_branch_groups": 0,
        "same_branch_extra_rows": 0,
        "blocked_people": 0,
        "blocked_days": 0,
        "blocked_minutes": 0,
        "registered_here_blocked_elsewhere_people": 0,
        "registered_here_blocked_elsewhere_minutes": 0,
    }
    impact: dict[str, dict[str, int]] = defaultdict(lambda: dict(zero))

    for g in await _duplicate_groups(db, "all"):
        if g["confidence"] == "exact" and g["scope"] == "same_branch":
            row = impact[g["branch_ids"][0]]
            row["same_branch_groups"] += 1
            row["same_branch_extra_rows"] += len(g["members"]) - 1
            continue
        if g["scope"] != "cross_branch":
            continue  # สะกดใกล้เคียงในสาขาเดียวกัน — ดูได้ในแท็บคนซ้ำ ไม่นับเป็นผลกระทบข้ามสาขา
        prefix = "cross_branch" if g["confidence"] == "exact" else "similar"
        for m in g["members"]:
            impact[m["branch_id"]][f"{prefix}_people"] += 1
            impact[m["branch_id"]][f"{prefix}_minutes"] += m["minutes"]

    blocked = await _blocked_rows(db)
    for item in blocked["items"]:
        row = impact[item["sheet_branch_id"]]
        row["blocked_people"] += 1
        row["blocked_days"] += item["days"] or item["blocked_rows"]
        row["blocked_minutes"] += item["minutes"] or 0
        reg = impact[item["registered_branch_id"]]
        reg["registered_here_blocked_elsewhere_people"] += 1
        reg["registered_here_blocked_elsewhere_minutes"] += item["minutes"] or 0

    return [{"branch_id": bid, "branch_name": names.get(bid), **row} for bid, row in sorted(impact.items())]


@router.get("/closing/impact")
async def closing_impact(
    user: User = Depends(require_central_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """ผลกระทบรายสาขาของการรวมคนซ้ำและแถวที่ถูกกัน — ตัวเลขสำหรับใช้คุยก่อนตัดสิน."""
    branches = await _branch_impact(db)
    totals = (
        {k: sum(b[k] for b in branches) for k in branches[0] if k not in ("branch_id", "branch_name")}
        if branches
        else {}
    )
    return {"count": len(branches), "totals": totals, "branches": branches}


@router.get("/closing/blocked")
async def closing_blocked(
    user: User = Depends(require_central_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """คนที่กรอกใน sheet ของสาขาหนึ่งแต่ sync ไม่นับ เพราะชื่อลงทะเบียนอยู่อีกสาขา."""
    data = await _blocked_rows(db)
    return {"count": len(data["items"]), **data}


# ─── ส่งออก CSV ───────────────────────────────────────────────────────────────

_BRANCH_SQL = """
    SELECT b.id AS branch_id, b.name AS branch_name, b.province, g.name AS branch_group,
           COALESCE(p.n, 0) AS participants,
           COALESCE(r.individual_minutes, 0) AS individual_minutes,
           COALESCE(r.branch_bulk_minutes, 0) AS branch_bulk_minutes,
           COALESCE(r.individual_minutes, 0) + COALESCE(r.branch_bulk_minutes, 0) AS branch_minutes,
           COALESCE(r.external_orgs, 0) AS external_orgs,
           COALESCE(r.external_minutes, 0) AS external_minutes,
           COALESCE(r.total_minutes, 0) AS total_minutes,
           COALESCE(r.records, 0) AS records, r.first_date, r.last_date
    FROM branches b
    LEFT JOIN branch_groups g ON g.id = b.group_id
    LEFT JOIN (SELECT branch_id, COUNT(*) AS n FROM participants
               WHERE status = 'approved' GROUP BY branch_id) p ON p.branch_id = b.id
    LEFT JOIN (
      SELECT branch_id,
             SUM(minutes) FILTER (WHERE type = 'individual') AS individual_minutes,
             SUM(minutes) FILTER (WHERE type = 'bulk' AND org_id LIKE '%-00') AS branch_bulk_minutes,
             COUNT(DISTINCT org_id) FILTER (WHERE type = 'bulk' AND org_id NOT LIKE '%-00') AS external_orgs,
             SUM(minutes) FILTER (WHERE type = 'bulk' AND org_id NOT LIKE '%-00') AS external_minutes,
             SUM(minutes) AS total_minutes, COUNT(*) AS records,
             MIN(fdate) FILTER (WHERE fdate BETWEEN :start AND :end) AS first_date,
             MAX(fdate) FILTER (WHERE fdate BETWEEN :start AND :end) AS last_date
      FROM __REC__ r WHERE status = 'approved' GROUP BY branch_id
    ) r ON r.branch_id = b.id
    WHERE p.n > 0 OR r.records > 0
    ORDER BY b.id
"""

_ORG_SQL = """
    SELECT o.id AS org_id, o.name AS org_name, o.org_type, o.branch_id, b.name AS branch_name, b.province,
           o.max_participants AS registered_participants,
           COALESCE(r.records, 0) AS records, COALESCE(r.days, 0) AS days,
           r.avg_participants, r.max_participants_recorded,
           COALESCE(r.minutes, 0) AS minutes, r.first_date, r.last_date
    FROM organizations o
    JOIN branches b ON b.id = o.branch_id
    LEFT JOIN (
      SELECT org_id, COUNT(*) AS records, COUNT(DISTINCT date) AS days,
             ROUND(AVG(participant_count)) AS avg_participants,
             MAX(participant_count) AS max_participants_recorded,
             SUM(minutes) AS minutes,
             MIN(fdate) FILTER (WHERE fdate BETWEEN :start AND :end) AS first_date,
             MAX(fdate) FILTER (WHERE fdate BETWEEN :start AND :end) AS last_date
      FROM __REC__ r WHERE status = 'approved' AND type = 'bulk' GROUP BY org_id
    ) r ON r.org_id = o.id
    WHERE o.status = 'approved' AND (o.id NOT LIKE '%-00' OR r.records > 0)
    ORDER BY o.id
"""

_PARTICIPANT_SQL = """
    SELECT p.id AS participant_id, p.branch_id, b.name AS branch_name, b.province, p.member_code, p.prefix,
           BTRIM(p.first_name) AS first_name, BTRIM(p.last_name) AS last_name,
           COALESCE(s.minutes, 0) AS minutes, COALESCE(s.records, 0) AS records, COALESCE(s.days, 0) AS days,
           COALESCE(s.minutes_in_window_capped, 0) AS minutes_in_window_capped,
           s.first_date, s.last_date,
           COALESCE(s.minutes_out_of_window, 0) AS minutes_out_of_window,
           COALESCE(s.days_over_cap, 0) AS days_over_cap
    FROM participants p
    JOIN branches b ON b.id = p.branch_id
    LEFT JOIN (
      SELECT participant_id, SUM(m) AS minutes, SUM(n) AS records, COUNT(*) AS days,
             SUM(LEAST(m, :cap)) FILTER (WHERE in_window) AS minutes_in_window_capped,
             MIN(date) FILTER (WHERE in_window) AS first_date,
             MAX(date) FILTER (WHERE in_window) AS last_date,
             SUM(m) FILTER (WHERE NOT in_window) AS minutes_out_of_window,
             COUNT(*) FILTER (WHERE m > :cap) AS days_over_cap
      FROM (SELECT participant_id, fdate AS date, SUM(minutes) AS m, COUNT(*) AS n,
                   fdate BETWEEN :start AND :end AS in_window
            FROM __REC__ r WHERE status = 'approved' AND type = 'individual'
            GROUP BY participant_id, fdate) d
      GROUP BY participant_id
    ) s ON s.participant_id = p.id
    WHERE p.status = 'approved'
    ORDER BY p.branch_id, p.member_code NULLS LAST, p.id
"""

# หนึ่งแถวต่อหนึ่ง "คน": กลุ่มที่จับคู่ไว้ (person_links) นับเป็นคนเดียว · รวมแถวที่ถูกกันตอน sync ของคนนั้น
# นาทีสำหรับใบประกาศ = ผลรวมรายวันแบบไม่เกินเพดาน (ใช้กับทุกคน ไม่เฉพาะคนที่ถูกรวม)
_CERTIFICATE_SQL = """
    WITH person AS (
      SELECT p.id AS pid, COALESCE(l.group_key, 'p' || p.id) AS person
      FROM participants p
      LEFT JOIN person_links l ON l.participant_id = p.id AND l.cancelled_at IS NULL
      WHERE p.status = 'approved'
    ),
    src AS (
      SELECT pe.person, pe.pid, r.fdate AS date, r.minutes, FALSE AS blocked, r.fdate <> r.date AS year_fixed
      FROM __REC__ r JOIN person pe ON pe.pid = r.participant_id
      WHERE r.status = 'approved' AND r.type = 'individual'
      UNION ALL
      SELECT pe.person, pe.pid, __XDATE__, x.minutes, TRUE, __XDATE__ <> x.date
      FROM sync_blocked_rows x JOIN person pe ON pe.pid = x.registered_participant_id
      WHERE x.missing_since IS NULL  -- แถวที่หายจาก sheet ไม่นับ (ถ้าสาขาแก้วันที่ จะมีแถววันใหม่แทนแล้ว)
    ),
    day AS (
      SELECT person, date, SUM(minutes) AS m, SUM(minutes) FILTER (WHERE blocked) AS bm,
             SUM(minutes) FILTER (WHERE year_fixed) AS ym
      FROM src GROUP BY person, date
    ),
    agg AS (
      SELECT person, SUM(m) AS minutes_all, SUM(LEAST(m, :cap)) AS certificate_minutes, COUNT(*) AS days,
             COALESCE(SUM(bm), 0) AS blocked_minutes,
             COUNT(*) FILTER (WHERE m > :cap) AS days_over_cap,
             COALESCE(SUM(ym), 0) AS minutes_year_fixed,
             COALESCE(SUM(m) FILTER (WHERE date NOT BETWEEN :start AND :end), 0) AS minutes_out_of_window,
             MIN(date) FILTER (WHERE date BETWEEN :start AND :end) AS first_date,
             MAX(date) FILTER (WHERE date BETWEEN :start AND :end) AS last_date
      FROM day GROUP BY person
    ),
    pm AS (
      SELECT pid, SUM(minutes) AS m FROM src WHERE NOT blocked GROUP BY pid
    ),
    member AS (
      SELECT pe.person, p.id, p.branch_id, b.name AS branch_name, p.member_code, p.prefix,
             BTRIM(p.first_name) AS first_name, BTRIM(p.last_name) AS last_name,
             ROW_NUMBER() OVER (PARTITION BY pe.person ORDER BY COALESCE(pm.m, 0) DESC, p.id) AS rn
      FROM person pe
      JOIN participants p ON p.id = pe.pid
      JOIN branches b ON b.id = p.branch_id
      LEFT JOIN pm ON pm.pid = p.id
    ),
    grp AS (
      SELECT person, COUNT(*) AS linked_registrations,
             STRING_AGG(DISTINCT branch_id, ' ' ORDER BY branch_id) AS branch_ids,
             STRING_AGG(id::text, ' ' ORDER BY id) AS participant_ids
      FROM member GROUP BY person
    )
    SELECT m.prefix, m.first_name, m.last_name,
           m.branch_id AS main_branch_id, m.branch_name AS main_branch_name, m.member_code,
           COALESCE(a.certificate_minutes, 0) AS certificate_minutes,
           COALESCE(a.days, 0) AS days, a.first_date, a.last_date,
           COALESCE(a.minutes_all, 0) AS minutes_before_cap,
           COALESCE(a.blocked_minutes, 0) AS blocked_minutes_included,
           COALESCE(a.days_over_cap, 0) AS days_over_cap,
           COALESCE(a.minutes_year_fixed, 0) AS minutes_year_fixed,
           COALESCE(a.minutes_out_of_window, 0) AS minutes_out_of_window,
           g.linked_registrations, g.branch_ids, g.participant_ids
    FROM member m
    JOIN grp g ON g.person = m.person
    LEFT JOIN agg a ON a.person = m.person
    WHERE m.rn = 1
    ORDER BY m.branch_id, m.member_code NULLS LAST, m.id
"""

_SCOPE_LABEL = {"cross_branch": "ข้ามสาขา", "same_branch": "ในสาขาเดียวกัน"}
_CONFIDENCE_LABEL = {"exact": "ชื่อตรงกัน", "similar": "สะกดใกล้เคียง (ต้องยืนยัน)"}


def _csv_response(filename: str, header: list[str], rows: list[list[Any]]) -> StreamingResponse:
    """CSV แบบ UTF-8 BOM (เปิดใน Excel ได้ตรง)."""
    output = io.StringIO()
    output.write("\ufeff")
    writer = csv.writer(output)
    writer.writerow(header)
    for row in rows:
        writer.writerow(["" if v is None else v for v in row])
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.get("/closing/export/{kind}")
async def closing_export(
    kind: str,
    user: User = Depends(require_central_admin),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    """ส่งออก CSV: branches | organizations | participants | certificates | duplicates | blocked | impact | date_issues."""
    if kind in ("branches", "organizations"):
        result = await db.execute(_q(_BRANCH_SQL if kind == "branches" else _ORG_SQL), _WINDOW)
        return _csv_response(f"closing-{kind}.csv", list(result.keys()), [list(r) for r in result.all()])

    if kind == "participants":
        groups = await _duplicate_groups(db)
        dup = {m["participant_id"]: _SCOPE_LABEL[g["scope"]] for g in groups for m in g["members"]}
        result = await db.execute(_q(_PARTICIPANT_SQL), _WINDOW)
        header = [*result.keys(), "duplicate_status"]
        rows = [[*r, dup.get(r.participant_id, "")] for r in result.all()]
        return _csv_response("closing-participants.csv", header, rows)

    if kind == "duplicates":
        groups = await _duplicate_groups(db, "all")
        header = [
            "group_no",
            "confidence",
            "scope",
            "branch_id",
            "branch_name",
            "participant_id",
            "member_code",
            "prefix",
            "first_name",
            "last_name",
            "minutes",
            "days",
            "first_date",
            "last_date",
            "combined_minutes",
            "overlap_days",
            "combined_minutes_capped",
        ]
        rows = [
            [
                no,
                _CONFIDENCE_LABEL[g["confidence"]],
                _SCOPE_LABEL[g["scope"]],
                m["branch_id"],
                m["branch_name"],
                m["participant_id"],
                m["member_code"],
                m["prefix"],
                m["first_name"],
                m["last_name"],
                m["minutes"],
                m["days"],
                m["first_date"],
                m["last_date"],
                g["combined_minutes"],
                g["overlap_days"],
                g["combined_minutes_capped"],
            ]
            for no, g in enumerate(groups, start=1)
            for m in g["members"]
        ]
        return _csv_response("closing-duplicates.csv", header, rows)

    if kind == "date_issues":
        result = await db.execute(
            _q("""
            SELECT r.id AS record_id, r.type, r.branch_id, b.name AS branch_name, r.org_id,
                   r.date AS recorded_date, r.minutes, r.participant_count,
                   r.created_at::date AS entered_on, r.approved_by
            FROM __REC__ r JOIN branches b ON b.id = r.branch_id
            WHERE r.status = 'approved' AND r.fdate NOT BETWEEN :start AND :end
            ORDER BY r.branch_id, r.date, r.id
        """),
            _WINDOW,
        )
        return _csv_response("closing-date-issues.csv", list(result.keys()), [list(r) for r in result.all()])

    if kind == "certificates":
        groups = await _duplicate_groups(db)
        # ชื่อซ้ำที่ยังไม่ได้จับคู่/รวม — ถ้าปล่อยไว้คนเดียวกันจะได้มากกว่า 1 แถว
        unresolved = {
            str(m["participant_id"]): _SCOPE_LABEL[g["scope"]]
            for g in groups
            if not g["link_group_key"]
            for m in g["members"]
        }
        result = await db.execute(_q(_CERTIFICATE_SQL), _WINDOW)
        header = [*result.keys(), "unresolved_duplicate"]
        rows = []
        for r in result.all():
            flags = {unresolved[i] for i in r.participant_ids.split() if i in unresolved}
            rows.append([*r, " / ".join(sorted(flags))])
        return _csv_response("closing-certificates.csv", header, rows)

    if kind == "impact":
        branches = await _branch_impact(db)
        header = list(branches[0]) if branches else ["branch_id", "branch_name"]
        return _csv_response("closing-impact.csv", header, [[b[h] for h in header] for b in branches])

    if kind == "blocked":
        data = await _blocked_rows(db)
        header = [
            "name",
            "sheet_branch_id",
            "sheet_branch_name",
            "registered_branch_id",
            "registered_branch_name",
            "blocked_rows",
            "days",
            "minutes",
            "first_date",
            "last_date",
            "registered_minutes",
            "synced_at",
            "missing_days",
            "missing_minutes",
        ]
        return _csv_response("closing-blocked.csv", header, [[i[h] for h in header] for i in data["items"]])

    raise HTTPException(
        status_code=404,
        detail={
            "error": "UNKNOWN_EXPORT",
            "message": "kind ต้องเป็น branches, organizations, participants, certificates, duplicates, blocked, impact หรือ date_issues",
        },
    )
