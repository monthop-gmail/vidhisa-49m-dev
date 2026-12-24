import asyncio
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware

from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app.database import async_session
from app.routers import (
    auth,
    branch,
    branch_view,
    branches,
    closing,
    closing_actions,
    enrollments,
    feed,
    ggs,
    leaderboard,
    markers,
    organizations,
    participants,
    projection,
    records,
    sse,
    stats,
)

log = logging.getLogger("vidhisa.autosync")
AUTO_SYNC_INTERVAL_SECONDS = int(os.getenv("AUTO_SYNC_INTERVAL_SECONDS", str(3 * 3600)))
AUTO_SYNC_ENABLED = os.getenv("AUTO_SYNC_ENABLED", "true").lower() in ("1", "true", "yes")


async def _auto_sync_loop() -> None:
    await asyncio.sleep(60)  # give app a minute to settle before first run
    while True:
        try:
            async with async_session() as db:
                result = await ggs.sync_all_record_ind(db, auto_approve=True)
            log.info("auto-sync ok: %s", {k: result[k] for k in ("branches", "created", "updated") if k in result})
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("auto-sync failed: %s", exc)
        await asyncio.sleep(AUTO_SYNC_INTERVAL_SECONDS)


async def _ensure_sync_logs_table() -> None:
    """Idempotent: สร้าง sync_logs table ถ้ายังไม่มี (สำหรับ DB ที่ init ไว้ก่อนหน้า)."""
    from sqlalchemy import text
    from app.database import async_session
    ddl = """
    CREATE TABLE IF NOT EXISTS sync_logs (
        id                    BIGSERIAL PRIMARY KEY,
        branch_id             VARCHAR(10),
        sync_type             VARCHAR(20) NOT NULL,
        started_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        finished_at           TIMESTAMPTZ,
        status                VARCHAR(10) NOT NULL DEFAULT 'ok',
        created               INTEGER DEFAULT 0,
        updated               INTEGER DEFAULT 0,
        participants_created  INTEGER DEFAULT 0,
        error_count           INTEGER DEFAULT 0,
        errors                JSONB,
        message               TEXT,
        triggered_by          VARCHAR(20) DEFAULT 'auto'
    );
    CREATE INDEX IF NOT EXISTS idx_sync_logs_branch_finished ON sync_logs(branch_id, finished_at DESC);
    CREATE INDEX IF NOT EXISTS idx_sync_logs_finished ON sync_logs(finished_at DESC);
    """
    async with async_session() as db:
        for stmt in [s.strip() for s in ddl.split(";") if s.strip()]:
            await db.execute(text(stmt))
        await db.commit()


async def _ensure_sync_blocked_rows_table() -> None:
    """Idempotent: สร้าง sync_blocked_rows ถ้ายังไม่มี (ตรงกับ services/db/init/08-sync-blocked-rows.sql)."""
    from sqlalchemy import text
    from app.database import async_session
    ddl = """
    CREATE TABLE IF NOT EXISTS sync_blocked_rows (
        id                         BIGSERIAL PRIMARY KEY,
        branch_id                  VARCHAR(10) NOT NULL REFERENCES branches(id),
        name_key                   VARCHAR(250) NOT NULL,
        first_name                 VARCHAR(100) NOT NULL,
        last_name                  VARCHAR(100) NOT NULL DEFAULT '',
        member_code                VARCHAR(20),
        date                       DATE NOT NULL,
        morning                    INTEGER NOT NULL DEFAULT 0,
        afternoon                  INTEGER NOT NULL DEFAULT 0,
        evening                    INTEGER NOT NULL DEFAULT 0,
        minutes                    INTEGER NOT NULL DEFAULT 0,
        registered_branch_id       VARCHAR(10) NOT NULL,
        registered_participant_id  INTEGER,
        sheet_row                  INTEGER,
        first_seen_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        last_seen_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        missing_since              TIMESTAMPTZ,
        CONSTRAINT uq_sync_blocked_rows_key UNIQUE (branch_id, name_key, date)
    );
    CREATE INDEX IF NOT EXISTS idx_sync_blocked_rows_registered ON sync_blocked_rows(registered_participant_id)
    """
    async with async_session() as db:
        for stmt in [s.strip() for s in ddl.split(";") if s.strip()]:
            await db.execute(text(stmt))
        await db.commit()


async def _ensure_closing_actions_tables() -> None:
    """Idempotent: สร้าง person_links + closing_actions ถ้ายังไม่มี (ตรงกับ services/db/init/09-closing-actions.sql)."""
    from sqlalchemy import text
    from app.database import async_session
    ddl = """
    CREATE TABLE IF NOT EXISTS person_links (
        id              BIGSERIAL PRIMARY KEY,
        group_key       VARCHAR(40) NOT NULL,
        participant_id  INTEGER NOT NULL REFERENCES participants(id),
        reference       TEXT NOT NULL,
        note            TEXT,
        created_by      VARCHAR(100) NOT NULL,
        created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        cancelled_at    TIMESTAMPTZ,
        cancelled_by    VARCHAR(100)
    );

    CREATE UNIQUE INDEX IF NOT EXISTS uq_person_links_active_participant
        ON person_links(participant_id) WHERE cancelled_at IS NULL;
    CREATE INDEX IF NOT EXISTS idx_person_links_group ON person_links(group_key);

    CREATE TABLE IF NOT EXISTS closing_actions (
        id          BIGSERIAL PRIMARY KEY,
        action      VARCHAR(40) NOT NULL,
        reference   TEXT NOT NULL,
        note        TEXT,
        detail      JSONB NOT NULL,
        created_by  VARCHAR(100) NOT NULL,
        created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        undone_at   TIMESTAMPTZ,
        undone_by   VARCHAR(100)
    )
    """
    async with async_session() as db:
        for stmt in [s.strip() for s in ddl.split(";") if s.strip()]:
            await db.execute(text(stmt))
        await db.commit()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        await _ensure_sync_logs_table()
    except Exception as exc:
        log.exception("sync_logs bootstrap failed: %s", exc)
    try:
        await _ensure_sync_blocked_rows_table()
    except Exception as exc:
        log.exception("sync_blocked_rows bootstrap failed: %s", exc)
    try:
        await _ensure_closing_actions_tables()
    except Exception as exc:
        log.exception("closing actions bootstrap failed: %s", exc)
    task = asyncio.create_task(_auto_sync_loop()) if AUTO_SYNC_ENABLED else None
    try:
        yield
    finally:
        if task:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass


class NoCacheMiddleware(BaseHTTPMiddleware):
    """Middleware to prevent caching of API responses."""

    async def dispatch(self, request: Request, call_next):
        """Process request and add no-cache headers for API routes."""
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        return response


app = FastAPI(title="Vidhisa 49M API", version="0.1.0", lifespan=lifespan)

# Rate limiter for /api/branch-view/* endpoints (defined per-route in branch_view.py)
app.state.limiter = branch_view.limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(NoCacheMiddleware)
# CORS — จำกัด origin เฉพาะที่ trust (dashboard prod + local dev)
# override ได้ผ่าน env CORS_ORIGINS (comma-separated)
_DEFAULT_CORS = [
    "http://34.15.162.243:8080",   # production dashboard
    "http://localhost:8080",        # local dashboard
    "http://localhost:5173",        # admin-ui vite dev
    "http://localhost:5174",        # me-ui vite dev
]
_cors_env = os.getenv("CORS_ORIGINS", "").strip()
_cors_origins = [o.strip() for o in _cors_env.split(",") if o.strip()] if _cors_env else _DEFAULT_CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=True,
)

app.include_router(auth.router, prefix="/api")
app.include_router(enrollments.router, prefix="/api")
app.include_router(records.router, prefix="/api")
app.include_router(stats.router, prefix="/api")
app.include_router(projection.router, prefix="/api")
app.include_router(leaderboard.router, prefix="/api")
app.include_router(feed.router, prefix="/api")
app.include_router(branch.router, prefix="/api")
app.include_router(branches.router, prefix="/api")
app.include_router(markers.router, prefix="/api")
app.include_router(organizations.router, prefix="/api")
app.include_router(participants.router, prefix="/api")
app.include_router(ggs.router, prefix="/api")
app.include_router(sse.router, prefix="/api")
app.include_router(branch_view.router, prefix="/api")
app.include_router(closing.router, prefix="/api")
app.include_router(closing_actions.router, prefix="/api")


@app.get("/api/healthz")
async def health():
    """Health check endpoint returning service status."""
    return {
        "status": "ok",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "version": app.version,
    }
