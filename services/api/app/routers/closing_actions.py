"""Project closing actions — การดำเนินการที่แก้ข้อมูลจากเมนูปิดโครงการ (central admin เท่านั้น).

การอนุมัติรวมคนซ้ำทำนอกระบบ ทุก action จึงบังคับกรอก `reference` (ทำตามคำสั่ง/การแจ้งใด)
และบันทึกลง closing_actions ทุกครั้ง

- จับคู่คนเดียวกัน (person_links): ไม่ย้ายบันทึก ยอดรายสาขาไม่เปลี่ยน ยกเลิกได้ — ใช้กับข้ามสาขา หรือในสาขาที่ชื่อสะกดไม่ตรงกัน
- รวมซ้ำในสาขาเดียวกัน: ย้ายบันทึกไปรายการหลัก ไม่ลบและไม่แก้นาทีของบันทึกใด ยอดรวมจึงไม่เปลี่ยน ย้อนได้
"""

import json
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import require_central_admin
from app.closing_state import get_project_state
from app.config import MAX_DAILY_MINUTES
from app.database import get_db
from app.models import User
from app.routers.ggs import normalize_name_key

router = APIRouter()


def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"error": code, "message": message})


async def _log_action(
    db: AsyncSession, action: str, reference: str, note: str | None, detail: dict[str, Any], username: str
) -> int:
    result = await db.execute(
        text("""
        INSERT INTO closing_actions (action, reference, note, detail, created_by)
        VALUES (:action, :reference, :note, CAST(:detail AS JSONB), :by) RETURNING id
    """),
        {"action": action, "reference": reference, "note": note, "detail": json.dumps(detail), "by": username},
    )
    return int(result.scalar_one())


async def _approved_participants(db: AsyncSession, ids: list[int]) -> list[Any]:
    """ผู้เข้าร่วมตามรหัส — ล็อกแถวไว้จนจบ transaction กันการรวม/จับคู่คนเดียวกันพร้อมกัน."""
    rows = (
        await db.execute(
            text("""
        SELECT id, branch_id, member_code, first_name, last_name
        FROM participants WHERE id = ANY(:ids) AND status = 'approved' ORDER BY id FOR UPDATE
    """),
            {"ids": ids},
        )
    ).all()
    if len(rows) != len(set(ids)):
        found = {r.id for r in rows}
        missing = sorted(set(ids) - found)
        raise _error(404, "PARTICIPANT_NOT_FOUND", f"ไม่พบผู้เข้าร่วมสถานะ approved รหัส {missing}")
    return list(rows)


# ─── จับคู่คนเดียวกันข้ามสาขา ────────────────────────────────────────────────


class LinkCreate(BaseModel):
    participant_ids: list[int] = Field(min_length=2, max_length=10)
    reference: str = Field(min_length=3, max_length=500)
    note: str | None = Field(default=None, max_length=1000)


class ReferenceBody(BaseModel):
    reference: str = Field(min_length=3, max_length=500)
    note: str | None = Field(default=None, max_length=1000)


@router.get("/closing/links")
async def list_links(
    include_cancelled: bool = False,
    user: User = Depends(require_central_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """กลุ่มที่จับคู่ไว้ พร้อมยอดสำหรับใบประกาศของแต่ละกลุ่ม."""
    rows = (
        await db.execute(
            text("""
        SELECT l.group_key, l.reference, l.note, l.created_by, l.created_at, l.cancelled_at, l.cancelled_by,
               p.id AS participant_id, p.branch_id, b.name AS branch_name, p.member_code, p.prefix,
               BTRIM(p.first_name) AS first_name, BTRIM(p.last_name) AS last_name,
               COALESCE((SELECT SUM(r.minutes) FROM records r
                          WHERE r.participant_id = p.id AND r.status = 'approved' AND r.type = 'individual'), 0) AS minutes
        FROM person_links l
        JOIN participants p ON p.id = l.participant_id
        JOIN branches b ON b.id = p.branch_id
        WHERE (:all OR l.cancelled_at IS NULL)
        ORDER BY l.created_at DESC, l.group_key, p.branch_id, p.id
    """),
            {"all": include_cancelled},
        )
    ).all()
    capped = dict(
        (
            await db.execute(
                text("""
        SELECT group_key, SUM(LEAST(m, :cap)) FROM (
          SELECT l.group_key, r.date, SUM(r.minutes) AS m
          FROM person_links l JOIN records r ON r.participant_id = l.participant_id
          WHERE l.cancelled_at IS NULL AND r.status = 'approved' AND r.type = 'individual'
          GROUP BY l.group_key, r.date
        ) d GROUP BY group_key
    """),
                {"cap": MAX_DAILY_MINUTES},
            )
        ).all()
    )
    groups: dict[str, dict[str, Any]] = {}
    for r in rows:
        g = groups.setdefault(
            r.group_key,
            {
                "group_key": r.group_key,
                "reference": r.reference,
                "note": r.note,
                "created_by": r.created_by,
                "created_at": r.created_at.isoformat(),
                "cancelled_at": r.cancelled_at.isoformat() if r.cancelled_at else None,
                "cancelled_by": r.cancelled_by,
                "combined_minutes": 0,
                "combined_minutes_capped": int(capped.get(r.group_key, 0)) if not r.cancelled_at else None,
                "members": [],
            },
        )
        g["combined_minutes"] += int(r.minutes)
        g["members"].append(
            {
                "participant_id": r.participant_id,
                "branch_id": r.branch_id,
                "branch_name": r.branch_name,
                "member_code": r.member_code,
                "prefix": r.prefix,
                "first_name": r.first_name,
                "last_name": r.last_name,
                "minutes": int(r.minutes),
            }
        )
    return {"count": len(groups), "groups": list(groups.values())}


@router.post("/closing/links", status_code=201)
async def create_link(
    body: LinkCreate,
    user: User = Depends(require_central_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """จับคู่ participant ตั้งแต่ 2 รายการว่าเป็นคนเดียวกัน — ไม่ย้ายบันทึก.

    ใช้กับคนที่อยู่คนละสาขา หรืออยู่สาขาเดียวกันแต่ชื่อสะกดไม่ตรงกัน (รวมในสาขาไม่ได้)
    """
    ids = sorted(set(body.participant_ids))
    if len(ids) < 2:
        raise _error(400, "NEED_TWO_PARTICIPANTS", "ต้องระบุผู้เข้าร่วมอย่างน้อย 2 รายการที่ไม่ซ้ำกัน")
    people = await _approved_participants(db, ids)
    same_branch = len({p.branch_id for p in people}) == 1
    if same_branch and len({normalize_name_key(p.first_name or "", p.last_name or "") for p in people}) == 1:
        raise _error(
            400,
            "SAME_BRANCH_USE_MERGE",
            "ทุกรายการอยู่สาขาเดียวกันและชื่อตรงกัน — ใช้การรวมซ้ำในสาขา (/closing/same-branch-merge) แทนการจับคู่",
        )
    taken = (
        (
            await db.execute(
                text(
                    "SELECT participant_id FROM person_links WHERE cancelled_at IS NULL AND participant_id = ANY(:ids)"
                ),
                {"ids": ids},
            )
        )
        .scalars()
        .all()
    )
    if taken:
        raise _error(409, "ALREADY_LINKED", f"รหัส {sorted(taken)} ถูกจับคู่อยู่แล้ว — ยกเลิกกลุ่มเดิมก่อน")

    group_key = uuid.uuid4().hex
    for pid in ids:
        await db.execute(
            text("""
            INSERT INTO person_links (group_key, participant_id, reference, note, created_by)
            VALUES (:g, :pid, :ref, :note, :by)
        """),
            {"g": group_key, "pid": pid, "ref": body.reference.strip(), "note": body.note, "by": user.username},
        )
    action_id = await _log_action(
        db,
        "link_create",
        body.reference.strip(),
        body.note,
        {"group_key": group_key, "participant_ids": ids, "branch_ids": sorted({p.branch_id for p in people})},
        user.username,
    )
    await db.commit()
    return {"group_key": group_key, "participant_ids": ids, "action_id": action_id}


@router.post("/closing/links/{group_key}/cancel")
async def cancel_link(
    group_key: str,
    body: ReferenceBody,
    user: User = Depends(require_central_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """ยกเลิกการจับคู่ (เก็บประวัติไว้ ไม่ลบแถว)."""
    result = await db.execute(
        text("""
        UPDATE person_links SET cancelled_at = NOW(), cancelled_by = :by
        WHERE group_key = :g AND cancelled_at IS NULL RETURNING participant_id
    """),
        {"g": group_key, "by": user.username},
    )
    ids = sorted(result.scalars().all())
    if not ids:
        raise _error(404, "LINK_NOT_FOUND", "ไม่พบกลุ่มจับคู่ที่ยังใช้งานอยู่")
    action_id = await _log_action(
        db,
        "link_cancel",
        body.reference.strip(),
        body.note,
        {"group_key": group_key, "participant_ids": ids},
        user.username,
    )
    await db.commit()
    return {"group_key": group_key, "participant_ids": ids, "action_id": action_id}


# ─── รวมซ้ำในสาขาเดียวกัน ────────────────────────────────────────────────────


class SameBranchMerge(BaseModel):
    participant_ids: list[int] = Field(min_length=2, max_length=10)
    keep_id: int | None = None
    reference: str | None = Field(default=None, max_length=500)
    note: str | None = Field(default=None, max_length=1000)
    dry_run: bool = True


def _default_keeper(people: list[Any]) -> int:
    """รายการหลัก = มีรหัสสมาชิกก่อน แล้ว id สูงสุด — ตรงกับตัวที่ sync เลือกเมื่อชื่อซ้ำ."""
    return max(people, key=lambda p: (bool(p.member_code), p.id)).id


@router.post("/closing/same-branch-merge")
async def same_branch_merge(
    body: SameBranchMerge,
    user: User = Depends(require_central_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """รวมรายการลงทะเบียนซ้ำในสาขาเดียวกัน: ย้ายบันทึกไปรายการหลัก แล้วตั้งรายการที่เหลือเป็น rejected.

    ไม่ลบและไม่แก้นาทีของบันทึกใด — ยอดรวมและยอดสาขาเท่าเดิม ย้อนได้ด้วย /closing/actions/{id}/undo
    dry_run=true (ค่าเริ่มต้น) คืนผลที่จะเกิดโดยไม่แก้ข้อมูล
    """
    ids = sorted(set(body.participant_ids))
    if len(ids) < 2:
        raise _error(400, "NEED_TWO_PARTICIPANTS", "ต้องระบุผู้เข้าร่วมอย่างน้อย 2 รายการที่ไม่ซ้ำกัน")
    people = await _approved_participants(db, ids)
    if len({p.branch_id for p in people}) != 1:
        raise _error(400, "NOT_SAME_BRANCH", "รายการอยู่คนละสาขา — ใช้การจับคู่ (/closing/links) แทนการรวม")
    # ต้องเป็นชื่อเดียวกันตามวิธีที่ sync เทียบ ไม่อย่างนั้น sync รอบถัดไปจะสร้างรายการที่ถูกรวมขึ้นมาใหม่
    if len({normalize_name_key(p.first_name or "", p.last_name or "") for p in people}) != 1:
        raise _error(
            400,
            "NAME_MISMATCH",
            "ชื่อ-นามสกุลไม่ตรงกันตามวิธีที่ sync ใช้เทียบ — ถ้ารวม sync รอบถัดไปจะสร้างรายการซ้ำขึ้นใหม่ ให้แก้ชื่อใน sheet ให้ตรงกันก่อน",
        )
    linked = (
        (
            await db.execute(
                text(
                    "SELECT participant_id FROM person_links WHERE cancelled_at IS NULL AND participant_id = ANY(:ids)"
                ),
                {"ids": ids},
            )
        )
        .scalars()
        .all()
    )
    keep_id = body.keep_id if body.keep_id is not None else _default_keeper(people)
    if keep_id not in ids:
        raise _error(400, "KEEP_NOT_IN_GROUP", "keep_id ต้องเป็นหนึ่งใน participant_ids")
    loser_ids = [i for i in ids if i != keep_id]
    if set(linked) & set(loser_ids):
        raise _error(409, "LOSER_IS_LINKED", "รายการที่จะถูกรวมมีการจับคู่ข้ามสาขาอยู่ — ยกเลิกการจับคู่ก่อน")

    records = (
        await db.execute(
            text("""
        SELECT id, participant_id, date, minutes FROM records
        WHERE participant_id = ANY(:ids) ORDER BY id
    """),
            {"ids": ids},
        )
    ).all()
    keeper_dates = {r.date for r in records if r.participant_id == keep_id}
    moving = [r for r in records if r.participant_id != keep_id]
    moved_map: dict[str, list[int]] = {}
    for r in moving:
        moved_map.setdefault(str(r.participant_id), []).append(r.id)
    preview = {
        "dry_run": body.dry_run,
        "branch_id": people[0].branch_id,
        "keep_id": keep_id,
        "merged_ids": loser_ids,
        "records_moved": len(moving),
        "minutes_moved": sum(int(r.minutes) for r in moving),
        "same_day_overlaps": sum(1 for r in moving if r.date in keeper_dates),
        "total_minutes_unchanged": True,
    }
    if body.dry_run:
        return preview

    reference = (body.reference or "").strip()
    if len(reference) < 3:
        raise _error(400, "REFERENCE_REQUIRED", "ต้องกรอก reference (ทำตามคำสั่ง/การแจ้งใด) ก่อนรวมจริง")
    await db.execute(
        text("UPDATE records SET participant_id = :keep WHERE participant_id = ANY(:losers)"),
        {"keep": keep_id, "losers": loser_ids},
    )
    # แถวที่ถูกกันตอน sync ของรายการที่ถูกรวมต้องตามไปด้วย ไม่อย่างนั้นนาทีหายจากใบประกาศ
    moved_blocked: dict[str, list[int]] = {}
    for loser_id in loser_ids:
        result = await db.execute(
            text("""
            UPDATE sync_blocked_rows SET registered_participant_id = :keep
            WHERE registered_participant_id = :loser RETURNING id
        """),
            {"keep": keep_id, "loser": loser_id},
        )
        if blocked_ids := sorted(result.scalars().all()):
            moved_blocked[str(loser_id)] = blocked_ids
    await db.execute(
        text("UPDATE participants SET status = 'rejected' WHERE id = ANY(:losers)"),
        {"losers": loser_ids},
    )
    action_id = await _log_action(
        db,
        "same_branch_merge",
        reference,
        body.note,
        {
            "branch_id": people[0].branch_id,
            "keep_id": keep_id,
            "merged_ids": loser_ids,
            "moved_records": moved_map,
            "moved_blocked": moved_blocked,
        },
        user.username,
    )
    await db.commit()
    return {**preview, "action_id": action_id}


# ─── ปิด/เปิดรับข้อมูล ──────────────────────────────────────────────────────


@router.get("/closing/state")
async def project_state(user: User = Depends(require_central_admin)) -> dict[str, Any]:
    """สถานะปิดรับข้อมูล: closed, since, by, reference."""
    return await get_project_state()


async def _set_state(action: str, body: "ReferenceBody", user: User, db: AsyncSession) -> dict[str, Any]:
    closing = action == "project_close"
    if (await get_project_state())["closed"] == closing:
        raise _error(409, "STATE_UNCHANGED", "ปิดรับข้อมูลอยู่แล้ว" if closing else "เปิดรับข้อมูลอยู่แล้ว")
    pending = (await db.execute(text("SELECT COUNT(*) FROM records WHERE status = 'pending'"))).scalar_one()
    action_id = await _log_action(
        db, action, body.reference.strip(), body.note, {"pending_records_at_that_time": int(pending)}, user.username
    )
    await db.commit()
    return {**(await get_project_state()), "action_id": action_id}


@router.post("/closing/state/close")
async def close_project(
    body: ReferenceBody,
    user: User = Depends(require_central_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """ปิดรับข้อมูล: หยุดรับบันทึกใหม่ (POST /records, /records/import) และข้าม sync Google Sheet.

    ไม่แก้ข้อมูลใด เปิดกลับได้ · การอนุมัติบันทึกที่ค้าง การจับคู่/รวม และการส่งออกยังทำได้
    """
    return await _set_state("project_close", body, user, db)


@router.post("/closing/state/reopen")
async def reopen_project(
    body: ReferenceBody,
    user: User = Depends(require_central_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """เปิดรับข้อมูลอีกครั้ง — sync อัตโนมัติจะกลับมาทำงานในรอบถัดไป."""
    return await _set_state("project_reopen", body, user, db)


# ─── ประวัติ + ย้อนการรวม ────────────────────────────────────────────────────


@router.get("/closing/actions")
async def list_actions(
    limit: int = 200,
    user: User = Depends(require_central_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """ประวัติการดำเนินการจากเมนูปิดโครงการ ล่าสุดก่อน."""
    rows = (
        await db.execute(
            text("""
        SELECT id, action, reference, note, detail, created_by, created_at, undone_at, undone_by
        FROM closing_actions ORDER BY id DESC LIMIT :limit
    """),
            {"limit": max(1, min(limit, 1000))},
        )
    ).all()
    return {
        "count": len(rows),
        "actions": [
            {
                "id": r.id,
                "action": r.action,
                "reference": r.reference,
                "note": r.note,
                "detail": {k: v for k, v in r.detail.items() if k not in ("moved_records", "moved_blocked")}
                | (
                    {"records_moved": sum(len(v) for v in r.detail["moved_records"].values())}
                    if "moved_records" in r.detail
                    else {}
                ),
                "created_by": r.created_by,
                "created_at": r.created_at.isoformat(),
                "undone_at": r.undone_at.isoformat() if r.undone_at else None,
                "undone_by": r.undone_by,
                "can_undo": r.action == "same_branch_merge" and r.undone_at is None,
            }
            for r in rows
        ],
    }


@router.post("/closing/actions/{action_id}/undo")
async def undo_action(
    action_id: int,
    body: ReferenceBody,
    user: User = Depends(require_central_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """ย้อนการรวมซ้ำในสาขา: ย้ายบันทึกกลับรายการเดิมและคืนสถานะ approved.

    ย้ายกลับเฉพาะบันทึกที่ยังอยู่กับรายการหลัก (บันทึกที่ถูกแก้/ลบภายหลังจะไม่ถูกแตะ)
    """
    row = (
        await db.execute(
            text("SELECT action, detail, undone_at FROM closing_actions WHERE id = :id FOR UPDATE"), {"id": action_id}
        )
    ).first()
    if row is None:
        raise _error(404, "ACTION_NOT_FOUND", "ไม่พบรายการ")
    if row.action != "same_branch_merge":
        raise _error(400, "NOT_UNDOABLE", "ย้อนได้เฉพาะการรวมซ้ำในสาขา — การจับคู่ให้ใช้ยกเลิกการจับคู่")
    if row.undone_at is not None:
        raise _error(409, "ALREADY_UNDONE", "รายการนี้ถูกย้อนไปแล้ว")

    detail = row.detail
    keep_id = int(detail["keep_id"])
    later = (
        await db.execute(
            text("""
        SELECT id FROM closing_actions
        WHERE action = 'same_branch_merge' AND undone_at IS NULL AND id > :id
          AND detail->'merged_ids' @> to_jsonb(CAST(:keep AS INTEGER))
        ORDER BY id DESC LIMIT 1
    """),
            {"id": action_id, "keep": keep_id},
        )
    ).scalar_one_or_none()
    if later is not None:
        raise _error(
            409, "UNDO_LATER_MERGE_FIRST", f"รายการหลักถูกรวมต่อไปอีกในรายการที่ {later} — ย้อนรายการที่ {later} ก่อน"
        )
    restored = 0
    for loser_id, record_ids in detail["moved_records"].items():
        result = await db.execute(
            text("""
            UPDATE records SET participant_id = :loser
            WHERE id = ANY(:rids) AND participant_id = :keep RETURNING id
        """),
            {"loser": int(loser_id), "rids": record_ids, "keep": keep_id},
        )
        restored += len(result.all())
    for loser_id, blocked_ids in detail.get("moved_blocked", {}).items():
        await db.execute(
            text("""
            UPDATE sync_blocked_rows SET registered_participant_id = :loser
            WHERE id = ANY(:ids) AND registered_participant_id = :keep
        """),
            {"loser": int(loser_id), "ids": blocked_ids, "keep": keep_id},
        )
    await db.execute(
        text("UPDATE participants SET status = 'approved' WHERE id = ANY(:ids) AND status = 'rejected'"),
        {"ids": [int(i) for i in detail["merged_ids"]]},
    )
    await db.execute(
        text("UPDATE closing_actions SET undone_at = NOW(), undone_by = :by WHERE id = :id"),
        {"by": user.username, "id": action_id},
    )
    undo_id = await _log_action(
        db,
        "same_branch_merge_undo",
        body.reference.strip(),
        body.note,
        {
            "undone_action_id": action_id,
            "keep_id": keep_id,
            "merged_ids": detail["merged_ids"],
            "records_restored": restored,
        },
        user.username,
    )
    await db.commit()
    return {"undone_action_id": action_id, "records_restored": restored, "action_id": undo_id}
