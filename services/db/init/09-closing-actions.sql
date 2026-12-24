-- =============================================
-- ปิดโครงการ — การจับคู่คนเดียวกันข้ามสาขา + ประวัติการดำเนินการ
-- =============================================

-- person_links: จับคู่ participant หลายรายการ (คนละสาขา) ว่าเป็นคนเดียวกัน
-- บันทึก (records) อยู่ที่เดิม ยอดรายสาขาไม่เปลี่ยน · ใช้ตอนคิดนาทีสำหรับใบประกาศเท่านั้น
-- ยกเลิก = ใส่ cancelled_at (ไม่ลบแถว)
CREATE TABLE IF NOT EXISTS person_links (
    id              BIGSERIAL PRIMARY KEY,
    group_key       VARCHAR(40) NOT NULL,                       -- รหัสกลุ่ม (uuid hex)
    participant_id  INTEGER NOT NULL REFERENCES participants(id),
    reference       TEXT NOT NULL,                              -- ทำตามคำสั่ง/การแจ้งใด
    note            TEXT,
    created_by      VARCHAR(100) NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    cancelled_at    TIMESTAMPTZ,
    cancelled_by    VARCHAR(100)
);

-- participant หนึ่งรายการอยู่ได้กลุ่มเดียวในเวลาเดียวกัน
CREATE UNIQUE INDEX IF NOT EXISTS uq_person_links_active_participant
    ON person_links(participant_id) WHERE cancelled_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_person_links_group ON person_links(group_key);

-- closing_actions: ประวัติทุกการดำเนินการที่แก้ข้อมูลจากเมนูปิดโครงการ
CREATE TABLE IF NOT EXISTS closing_actions (
    id          BIGSERIAL PRIMARY KEY,
    action      VARCHAR(40) NOT NULL,   -- link_create | link_cancel | same_branch_merge | same_branch_merge_undo
    reference   TEXT NOT NULL,
    note        TEXT,
    detail      JSONB NOT NULL,         -- รหัสที่เกี่ยวข้อง (ไม่มีชื่อคน) — ใช้ย้อนการรวมในสาขาได้
    created_by  VARCHAR(100) NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    undone_at   TIMESTAMPTZ,
    undone_by   VARCHAR(100)
);
