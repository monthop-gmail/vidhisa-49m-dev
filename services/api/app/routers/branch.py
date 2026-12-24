"""Branch API endpoints."""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import get_current_user
from app.branch_auth import check_branch_access
from app.database import get_db
from app.models import Record, User

router = APIRouter()


@router.get("/branch/{branch_id}/pending")
async def get_pending(
    branch_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    """Get all pending records for a specific branch (ต้อง login และดูแลสาขานั้น)."""
    check_branch_access(user, branch_id)
    stmt = (
        select(Record)
        .where(
            Record.branch_id == branch_id,
            Record.status == "pending",
        )
        .order_by(Record.created_at.desc())
    )

    result = await db.execute(stmt)
    rows = result.scalars().all()

    return [
        {
            "id": r.id,
            "type": r.type,
            "name": r.name,
            "minutes": r.minutes,
            "date": str(r.date),
            "status": r.status,
            "flags": r.flags or [],
        }
        for r in rows
    ]
