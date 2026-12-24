"""สถานะปิดรับข้อมูลของโครงการ — อ่านจาก closing_actions (ใบล่าสุดของ project_close / project_reopen).

เมื่อปิด: สร้าง/นำเข้าบันทึกใหม่ไม่ได้ และ sync Google Sheet ถูกข้าม
ยังทำได้: อนุมัติ/ปฏิเสธบันทึกที่ค้าง, จับคู่/รวมคนซ้ำ, ส่งออก
"""

import logging
from typing import Any

from fastapi import HTTPException
from sqlalchemy import text

from app.database import async_session

log = logging.getLogger(__name__)

CLOSED_MESSAGE = "โครงการปิดรับข้อมูลแล้ว — ไม่รับบันทึกใหม่"


async def get_project_state() -> dict[str, Any]:
    """สถานะปัจจุบัน. ใช้ session ของตัวเอง — ถ้าอ่านไม่ได้ (เช่น ตารางยังไม่ถูกสร้าง) ถือว่า "เปิด"

    เลือก fail-open เพราะความผิดพลาดของฟีเจอร์ปิดโครงการต้องไม่ทำให้การบันทึกปกติหยุด
    """
    try:
        async with async_session() as db:
            row = (
                await db.execute(
                    text("""
                SELECT action, reference, created_by, created_at FROM closing_actions
                WHERE action IN ('project_close', 'project_reopen') ORDER BY id DESC LIMIT 1
            """)
                )
            ).first()
    except Exception as exc:
        log.warning("project state unreadable — treating as open: %s", exc)
        return {"closed": False, "since": None, "by": None, "reference": None}
    if row is None:
        return {"closed": False, "since": None, "by": None, "reference": None}
    return {
        "closed": row.action == "project_close",
        "since": row.created_at.isoformat(),
        "by": row.created_by,
        "reference": row.reference,
    }


async def is_project_closed() -> bool:
    return bool((await get_project_state())["closed"])


async def ensure_project_open() -> None:
    """FastAPI dependency: 409 PROJECT_CLOSED เมื่อปิดรับข้อมูลแล้ว."""
    if await is_project_closed():
        raise HTTPException(status_code=409, detail={"error": "PROJECT_CLOSED", "message": CLOSED_MESSAGE})
