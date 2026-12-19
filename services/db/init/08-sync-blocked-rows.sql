-- =============================================
-- Sync Blocked Rows — แถวใน Google Sheet ที่ sync ไม่นับ เพราะชื่อลงทะเบียนอยู่สาขาอื่น
-- เก็บไว้รอตัดสินตอนปิดโครงการ · ไม่เข้ายอดรวม · ตารางนี้ตรงกับ sheet ปัจจุบันของแต่ละสาขา
-- (sync ลบแถวที่ไม่ถูกกันแล้วออกเองทุกรอบ)
-- =============================================

CREATE TABLE IF NOT EXISTS sync_blocked_rows (
    id                         BIGSERIAL PRIMARY KEY,
    branch_id                  VARCHAR(10) NOT NULL REFERENCES branches(id),  -- สาขาเจ้าของ sheet
    name_key                   VARCHAR(250) NOT NULL,                         -- normalize_name_key(first, last)
    first_name                 VARCHAR(100) NOT NULL,
    last_name                  VARCHAR(100) NOT NULL DEFAULT '',
    member_code                VARCHAR(20),
    date                       DATE NOT NULL,
    morning                    INTEGER NOT NULL DEFAULT 0,
    afternoon                  INTEGER NOT NULL DEFAULT 0,
    evening                    INTEGER NOT NULL DEFAULT 0,
    minutes                    INTEGER NOT NULL DEFAULT 0,                    -- (เช้า+กลางวัน+เย็น) x 5
    registered_branch_id       VARCHAR(10) NOT NULL,                          -- สาขาที่ชื่อนี้ลงทะเบียนอยู่
    registered_participant_id  INTEGER,
    sheet_row                  INTEGER,
    first_seen_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_sync_blocked_rows_key UNIQUE (branch_id, name_key, date)
);

CREATE INDEX IF NOT EXISTS idx_sync_blocked_rows_registered
    ON sync_blocked_rows(registered_participant_id);
