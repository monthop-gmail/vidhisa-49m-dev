# API Spec — วิทิสา 49 ล้านนาที (admin-side)

> สถานะ: **implemented + deployed** — สะท้อน endpoints ที่มีอยู่จริงบน main branch
>
> **API public read-only สำหรับ me-ui (no auth):** ดูที่ [branch-view-api-spec.md](branch-view-api-spec.md)

## หลักการ

- **API-First** — ตกลง contract ก่อน ทีม UI + ทีม API ทำงานคู่ขนานได้
- **REST JSON** — ใช้ง่าย ทุกภาษาเรียกได้
- **JWT Auth** — POST `/api/auth/login` คืน `{token, user}` → ใส่ใน header `Authorization: Bearer <token>`
- **Role-based scoping** — `branch_admin` เห็นเฉพาะข้อมูลสาขาตัวเอง (filter ใน list endpoints อัตโนมัติ); `central_admin` เห็นทั้งหมด

---

## 1. บันทึกผล (Records)

### GET /api/records — รายการบันทึก (ต้อง login)

**Query:** `?branch_id=B001&record_type=bulk&status=pending`

```json
[
  {
    "id": 1, "type": "bulk", "branch_id": "B001",
    "org_id": "ORG001", "participant_id": null,
    "name": "โรงเรียนสาธิต มศว", "minutes": 2500,
    "participant_count": 500,
    "morning_male": 100, "morning_female": 150, "morning_unspecified": 0,
    "afternoon_male": 80, "afternoon_female": 120, "afternoon_unspecified": 0,
    "evening_male": 20, "evening_female": 30, "evening_unspecified": 0,
    "date": "2026-05-15", "status": "pending",
    "submitted_by": "ครูสมใจ"
  }
]
```

### GET /api/records/export — ดาวน์โหลด CSV (UTF-8 BOM, ต้อง login)

**Query:** `?branch_id=B001&record_type=bulk`

### POST /api/records/import — อัพโหลด CSV (upsert)

**Request:** `multipart/form-data` — field `file` (CSV)

**Required headers:** `type`, `branch_id`, `name`, `minutes`, `date`

**Upsert:** ถ้า `branch_id + org_id + name + date` ซ้ำ → อัพเดตแทนสร้างใหม่

```json
{ "created": 5, "updated": 2, "errors": [], "message": "นำเข้าสำเร็จ: สร้างใหม่ 5, อัพเดท 2" }
```

### POST /api/records — บันทึกยอดนาที (upsert)

> **Upsert:** ถ้า `branch_id + org_id + name + date` ตรงกับรายการที่มีอยู่ → อัพเดตแทนสร้างใหม่

**กรณีองค์กร/โรงเรียน (Bulk)**
```json
{
  "type": "bulk",
  "branch_id": "B001",
  "org_id": "ORG001",
  "name": "โรงเรียนสาธิต มศว",
  "participant_count": 500,
  "minutes_per_person": 5,
  "minutes": 2500,
  "morning_male": 100, "morning_female": 150, "morning_unspecified": 0,
  "afternoon_male": 80, "afternoon_female": 120, "afternoon_unspecified": 0,
  "evening_male": 20, "evening_female": 30, "evening_unspecified": 0,
  "date": "2026-05-15",
  "photo_url": "https://...",
  "submitted_by": "ครูสมใจ",
  "submitted_phone": "081-xxx-xxxx"
}
```

**กรณีรายบุคคล (Individual)**
```json
{
  "type": "individual",
  "branch_id": "B001",
  "participant_id": 42,
  "name": "สมชาย",
  "minutes": 15,
  "morning_male": 1, "morning_female": 0, "morning_unspecified": 0,
  "afternoon_male": 1, "afternoon_female": 0, "afternoon_unspecified": 0,
  "evening_male": 1, "evening_female": 0, "evening_unspecified": 0,
  "date": "2026-05-15"
}
```

**Response: 201 Created**
```json
{
  "id": 1,
  "status": "pending",
  "message": "บันทึกสำเร็จ รอสาขาตรวจสอบ"
}
```

> ถ้า upsert สำเร็จ message จะเป็น `"อัพเดตบันทึกสำเร็จ รอสาขาตรวจสอบ"`

**Validation Rules (Anti-fraud) — วิทิสาสมาธิ: ครั้งละ 5 นาที, 3 ครั้ง/วัน:**
- `minutes` ต่อครั้ง: ไม่เกิน **5 นาที** (individual)
- `minutes` ต่อวันต่อคน: ไม่เกิน **15 นาที** (3 ครั้ง × 5)
- `total_minutes` ต่อองค์กร: ไม่เกิน `participant_count × 5`
- Cooldown: ✅ **ยืนยัน = 0** (ไม่ใช้)

---

## 2. สถิติ (Stats)

### GET /api/stats/total — ยอดรวมทั้งโครงการ

```json
{
  "total_minutes": 12500000,
  "total_records": 250000,
  "total_branches": 205,
  "total_orgs": 1500,
  "last_updated": "2026-05-15T14:30:00+07:00"
}
```

### GET /api/stats/by-province — ยอดแยกรายจังหวัด

```json
[
  { "province": "กรุงเทพมหานคร", "code": "TH-10", "minutes": 1200000, "records": 25000 },
  { "province": "เชียงใหม่", "code": "TH-50", "minutes": 800000, "records": 18000 },
  ...
]
```

### GET /api/stats/by-group — ยอดแยกราย 30 กลุ่มสาขา

```json
[
  {
    "group_id": "G08",
    "group_name": "กลุ่ม 8",
    "provinces": ["เพชรบุรี", "ราชบุรี", "สมุทรสงคราม"],
    "province_codes": ["TH-76", "TH-70", "TH-75"],
    "minutes": 950000,
    "branches_count": 12
  },
  ...
]
```

> ใช้สำหรับ Map มุมมอง "กลุ่มสาขา" — จังหวัดในกลุ่มเดียวกันจะแสดงสีเดียวกัน

### GET /api/stats/by-branch — ยอดแยกรายสาขา

```json
[
  { "branch_id": "B001", "branch_name": "สาขา 1", "province": "กรุงเทพมหานคร", "minutes": 500000 },
  ...
]
```

### GET /api/stats/daily — ยอดรายวัน (สำหรับกราฟ)

**Query:** `?from=2026-05-01&to=2026-05-15`

```json
[
  { "date": "2026-05-01", "minutes": 380000 },
  { "date": "2026-05-02", "minutes": 420000 },
  ...
]
```

---

## 3. คาดการณ์ (Projection)

### GET /api/projection — ตัวเลขคาดการณ์

```json
{
  "target_minutes": 49000000,
  "current_minutes": 12500000,
  "remaining_minutes": 36500000,
  "deadline": "2026-07-31",
  "days_remaining": 77,
  "daily_rate_current": 400000,
  "daily_rate_needed": 474026,
  "estimated_completion_date": "2026-08-22",
  "on_track": false
}
```

---

## 4. Leaderboard

### GET /api/leaderboard — อันดับสูงสุด

**Query:** `?type=org&limit=10`

```json
[
  { "rank": 1, "name": "โรงเรียนสาธิต มศว", "branch": "สาขา 1", "minutes": 125000 },
  { "rank": 2, "name": "กองกายภาพ ม.เกษตร", "branch": "สาขา 5", "minutes": 98000 },
  ...
]
```

**Query:** `?type=branch&limit=10`

```json
[
  { "rank": 1, "branch_id": "B001", "branch_name": "สาขา 1", "minutes": 2500000 },
  ...
]
```

---

## 5. Live Feed

### GET /api/feed — รายการบันทึกล่าสุด

**Query:** `?limit=20`

```json
[
  {
    "id": "R00500",
    "message": "คุณสมชาย จากสาขา 10 เพิ่งสะสมเพิ่ม 15 นาที",
    "minutes": 15,
    "type": "individual",
    "timestamp": "2026-05-15T14:28:00+07:00"
  },
  {
    "id": "R00499",
    "message": "โรงเรียนอนุบาลฯ ร่วมสะสมยอดรวม 2,500 นาที",
    "minutes": 2500,
    "type": "bulk",
    "timestamp": "2026-05-15T14:25:00+07:00"
  }
]
```

---

## 6. สาขา — ตรวจสอบยอด (Branch Admin)

### GET /api/branch/{branch_id}/pending — รายการรออนุมัติ (ต้อง login)

```json
[
  {
    "id": "R00450",
    "type": "bulk",
    "org_name": "โรงเรียน...",
    "total_minutes": 2500,
    "date": "2026-05-15",
    "status": "pending",
    "flags": []
  },
  {
    "id": "R00430",
    "type": "individual",
    "name": "...",
    "minutes": 120,
    "date": "2026-05-15",
    "status": "pending",
    "flags": ["daily_limit_reached"]
  }
]
```

### PATCH /api/records/{id}/approve — สาขาอนุมัติ

```json
{ "status": "approved", "approved_by": "ผู้ดูแลสาขา 1" }
```

### PATCH /api/records/{id}/reject — สาขาปฏิเสธ

```json
{ "status": "rejected", "reason": "ยอดไม่ตรงกับหลักฐาน" }
```

---

## 7. องค์กร (Organizations)

### GET /api/organizations — รายการองค์กรทั้งหมด

ไม่ login ก็เรียกได้ (dashboard สาธารณะใช้) แต่ `email` และ `contact` จะเป็น `null`

```json
[
  {
    "id": "ORG001", "name": "โรงเรียนสาธิต มศว",
    "org_type": "โรงเรียน", "branch_id": null,
    "province": "กรุงเทพมหานคร",
    "total_minutes": 5000, "total_records": 10
  }
]
```

### GET /api/organizations/{org_id} — ดูรายละเอียดองค์กร (ต้อง login)

### POST /api/organizations — สร้างองค์กรใหม่

```json
{
  "id": "ORG016", "name": "โรงเรียนทดสอบ",
  "org_type": "โรงเรียน",
  "branch_id": null,
  "sub_district": "คลองเตย",
  "district": "คลองเตย",
  "province": "กรุงเทพมหานคร",
  "email": "test@school.ac.th",
  "max_participants": 500,
  "gender_male": 200, "gender_female": 280, "gender_unspecified": 20,
  "contact_name": "ครูสมใจ",
  "contact_phone": "081-xxx-xxxx",
  "contact_line_id": "@teacher",
  "enrolled_date": "2026-05-01",
  "enrolled_until": "2026-07-31"
}
```

> `branch_id` — ทุกองค์กรต้องลงทะเบียนกับสาขา (สาขาเป็นผู้บันทึก, นาทีเป็นขององค์กร)

### PUT /api/organizations/{org_id} — แก้ไของค์กร

### GET /api/organizations/export — ดาวน์โหลด CSV (UTF-8 BOM, ต้อง login)

### POST /api/organizations/import — อัพโหลด CSV (upsert)

**Request:** `multipart/form-data` — field `file` (CSV)

**Required headers:** `id`, `name`

```json
{ "created": 5, "updated": 2, "errors": [], "message": "นำเข้าสำเร็จ: สร้างใหม่ 5, อัพเดท 2" }
```

---

## 8. สาขา (Branches)

### GET /api/branches — รายการสาขาทั้งหมด (พร้อมยอดนาที)

> ยอดนาทีนับเฉพาะ `org_id LIKE 'PLJ-%'` (สถาบันพลังจิตตานุภาพ) ตามกฎการนับ

### GET /api/branches/{branch_id} — ดูรายละเอียดสาขา

### POST /api/branches — สร้างสาขาใหม่

### PUT /api/branches/{branch_id} — แก้ไขสาขา

### GET /api/branches/export — ดาวน์โหลด CSV

### POST /api/branches/import — อัพโหลด CSV (upsert)

**Required headers:** `id`, `name`, `province`, `province_code`

---

## 9. ผู้เข้าร่วม (Participants)

### GET /api/participants — รายการผู้เข้าร่วมรายบุคคล (ต้อง login)

**Query:** `?branch_id=B001`

```json
[
  {
    "id": 1, "branch_id": "B001",
    "prefix": "นาย", "first_name": "สมชาย", "last_name": "ใจดี",
    "gender": "male", "age": 35,
    "sub_district": "คลองเตย", "district": "คลองเตย", "province": "กรุงเทพมหานคร",
    "phone": "081-xxx-xxxx", "line_id": "@somchai",
    "enrolled_date": "2026-05-01", "privacy_accepted": true
  }
]
```

### GET /api/participants/{id} — ดูรายละเอียดผู้เข้าร่วม (ต้อง login)

### POST /api/participants — ลงทะเบียนผู้เข้าร่วมใหม่

```json
{
  "branch_id": "B001",
  "prefix": "นาย", "first_name": "สมชาย", "last_name": "ใจดี",
  "gender": "male", "age": 35,
  "sub_district": "คลองเตย", "district": "คลองเตย", "province": "กรุงเทพมหานคร",
  "phone": "081-xxx-xxxx", "line_id": "@somchai",
  "enrolled_date": "2026-05-01", "privacy_accepted": true
}
```

**Response: 201 Created**
```json
{ "id": 1, "name": "สมชาย ใจดี", "message": "ลงทะเบียนสำเร็จ" }
```

### PUT /api/participants/{id} — แก้ไขข้อมูลผู้เข้าร่วม

### GET /api/participants/export — ดาวน์โหลด CSV (UTF-8 BOM, ต้อง login)

**Query:** `?branch_id=B001`

### POST /api/participants/import — อัพโหลด CSV

**Request:** `multipart/form-data` — field `file` (CSV)

**Required headers:** `branch_id`, `first_name`, `last_name`

```json
{ "created": 10, "updated": 0, "errors": [], "message": "นำเข้าสำเร็จ: สร้างใหม่ 10" }
```

---

## 10. Real-time (SSE)

### GET /api/sse — Server-Sent Events stream

ส่ง event เมื่อมีการบันทึก/อนุมัติ/ปฏิเสธรายการ — Dashboard จะ refresh อัตโนมัติ

```
event: record
data: record

event: approved
data: approved
```

- Keepalive comment ทุก 30 วินาที
- Client ใช้ `EventSource` + fallback polling 60 วินาที

---

## 11. แผนที่ (Markers)

### GET /api/markers — จุดบนแผนที่ (สาขา + องค์กร)

```json
[
  { "type": "branch", "id": "B001", "name": "สาขา 1", "lat": 13.75, "lng": 100.5 },
  { "type": "org", "id": "ORG001", "name": "โรงเรียนสาธิต", "org_type": "โรงเรียน", "lat": 13.74, "lng": 100.53 }
]
```

---

## Error Response

```json
{
  "error": "DAILY_LIMIT_EXCEEDED",
  "message": "เกินเพดาน 120 นาทีต่อวัน",
  "detail": { "current_today": 110, "attempted": 30, "limit": 120 }
}
```

| Error Code | HTTP | สาเหตุ |
|-----------|------|--------|
| `INVALID_MINUTES` | 422 | จำนวนนาทีต้องมากกว่า 0 |
| `DAILY_LIMIT_EXCEEDED` | 422 | เกินเพดานนาทีต่อวัน |
| `SESSION_LIMIT_EXCEEDED` | 422 | เกินเพดานนาทีต่อครั้ง |
| `COOLDOWN_ACTIVE` | 422 | บันทึกถี่เกินไป รอ cooldown |
| `BULK_LIMIT_EXCEEDED` | 422 | ยอดองค์กรเกิน participant × เพดาน |
| `NOT_FOUND` | 404 | ไม่พบรายการ (approve/reject) |
| `INVALID_BRANCH` | 422 | ไม่พบสาขา |
| `HAS_RECORDS` | 409 | ลบ org ไม่ได้เพราะมี records ผูก |
| `PASSWORD_TOO_SHORT` | 400 | reset-password: รหัสผ่านสั้นกว่า 6 ตัวอักษร |
| `INVALID_TOKEN` / `NOT_AUTHENTICATED` | 401 | JWT ไม่ถูกต้อง / ไม่ได้ส่ง |
| `FORBIDDEN` | 403 | role ไม่พอ (เช่น branch_admin ทำของ central_admin) |

---

## Endpoints ที่เพิ่มหลังจาก spec เดิม

> รายการที่เพิ่มหลังจาก spec ฉบับแรก — รายละเอียดในโค้ด (`services/api/app/routers/`)

### Authentication (`auth.py`)
- `POST /api/auth/login` — login → คืน `{token, user}` (body field คือ `token` ไม่ใช่ `access_token`)
- `GET /api/auth/me` — ดู user ปัจจุบัน
- `POST /api/auth/change-password` — เปลี่ยนรหัสผ่านตัวเอง (รับ old + new)

### Branch enrollments + Users (`enrollments.py`)
- `GET /api/enrollments` — รายการสาขาขอเข้าร่วม
- `POST /api/enrollments/sync` — sync จาก GGS (central admin)
- `PATCH /api/enrollments/{id}/approve` — อนุมัติ → สร้าง users 3 บัญชี + PLJ org (`B{xxx}-00`)
- `PATCH /api/enrollments/{id}/reject`
- `PATCH /api/enrollments/{id}/update-branch` — แก้เลขสาขา + อัพเดท users
- `GET /api/users` — รายการผู้ใช้ (central admin)
- `PATCH /api/users/{id}` — แก้ username/email/phone/branch_id/status
- `POST /api/users/{id}/reset-password` — admin reset (≥6 ตัวอักษร)

### Branch view-link (`branches.py`)
- `GET /api/branches/{id}/view-link` — คืน `{branch_id, view_secret, record_form_url, view_url_path}` สำหรับ admin แชร์ลิงก์ me-ui

### Organizations
- `DELETE /api/organizations/{id}` — central admin ลบ org (block ถ้ามี records ผูก)

### GGS (`ggs.py`) — สำคัญสำหรับการดูดข้อมูลจาก Google Sheet
- `PATCH /api/ggs/set-url` — ตั้ง URL ต่อสาขา (normalize เป็น gviz JSON อัตโนมัติ — รับ `/edit?usp=sharing` ก็ได้)
  - sync บันทึกรายบุคคล (`ggs_url_record_ind`) อ่าน**แถวที่สาขาซ่อนหรือกรองไว้**ด้วย (gviz ไม่ส่งแถวเหล่านี้ จึงเติมจากไฟล์ export xlsx) · ถ้า export ไม่ได้จะใช้เฉพาะแถวที่มองเห็น
- `POST /api/ggs/sync-branch` — sync 1 สาขา (รับ `auto_approve: bool` optional)
- `POST /api/ggs/sync-all` — sync **ทุกสาขาที่มี URL** (central admin) — รวม `auto_approve` default true
- `POST /api/ggs/sync-org-enrollments` — sync central GGS หน่วยงานภายนอก → สร้าง orgs (`B{xxx}-NN`) pending
- `DELETE /api/ggs/branch/{branch_id}/records` — ลบ individual records ของสาขา (participants คงอยู่) สำหรับ re-sync ใหม่
- `GET /api/ggs/sources` — รายการ URL ของทุกสาขา (ต้อง login)

> **Background task:** `_auto_sync_loop` ใน `main.py` รัน `sync_all_record_ind(auto_approve=True)` ทุก 6 ชม. (env: `AUTO_SYNC_INTERVAL_SECONDS`, `AUTO_SYNC_ENABLED`)

### Public read-only API (me-ui)
ทั้งหมดอยู่ที่ `branch_view.py` ภายใต้ prefix `/api/branch-view/{branch_id}/{secret}/...` — ไม่ใช้ JWT, ใช้ `view_secret` เป็น auth + rate limit ผ่าน slowapi + audit log → ดู [branch-view-api-spec.md](branch-view-api-spec.md)

### ปิดโครงการ (`closing.py`) — อ่านอย่างเดียว, central admin เท่านั้น

ใช้กับเมนู "ปิดโครงการ" ใน admin-ui (`/admin-ui/closing`) ทุก endpoint ไม่แก้ข้อมูล
ช่วงโครงการและเพดานต่อวันอ่านจาก `config.py` (`START_DATE`, `DEADLINE`, `MAX_DAILY_MINUTES`)

- `GET /api/closing/summary` — ภาพรวม: นาทีรวม (วิธีนับเดียวกับ `/api/stats/total`) แยกรายบุคคล / รายกลุ่มของสาขา (`-00`) / หน่วยงานภายนอก, จำนวนสาขา หน่วยงาน ผู้ร่วม
- `GET /api/closing/readiness` — รายการตรวจก่อนปิด คืน `ready` + `checks[]` (`key`, `label`, `count`, `minutes`, `severity`, `hint`)
  - `severity`: `ok` (count = 0) | `blocker` | `warning` | `decision` | `info` — `ready = false` เมื่อมี `blocker`
  - keys: `pending_records` (blocker), `similar_names`, `out_of_window_dates`, `future_dates`, `over_daily_cap`, `duplicate_individual_records`, `duplicate_bulk_records`, `bulk_over_registered`, `duplicate_people_cross_branch`, `duplicate_people_same_branch`, `blocked_cross_branch`, `participants_without_records`, `placeholder_names`, `sync_failing_branches`
- `GET /api/closing/duplicates?scope=all|cross_branch|same_branch&confidence=exact|similar|all` — กลุ่ม participant (approved) ที่น่าจะเป็นคนเดียวกัน
  - `confidence=exact` (ค่าเริ่มต้น): `person_key` ตรงกัน — ต่อชื่อ+นามสกุล ตัดคำนำหน้า ช่องว่าง จุด ขีด และอักขระล่องหน (ต้องยาว ≥ 6 ตัวอักษร)
  - `confidence=similar`: `person_key` ต่างกันพอดี 1 ตัวอักษร (แทนที่/เพิ่ม/ขาด) ต่อกันเป็นทอดได้ · เฉพาะคีย์ยาว ≥ 8 และไม่มีตัวเลข · **ต้องให้สาขายืนยัน** อาจเป็นคนละคน · กลุ่มรวมทุกรายการของคีย์ที่เกี่ยวข้อง จึงอาจซ้ำกับกลุ่ม exact
  - ต่อกลุ่ม: `confidence`, `scope`, `combined_minutes` (รวมตรงๆ), `combined_minutes_capped` (รวมแบบไม่เกินเพดานต่อวัน), `combined_days`, `overlap_days` (วันที่มีบันทึกจากมากกว่า 1 รายการลงทะเบียน), `members[]`
  - ค่าไม่ถูกต้อง → 400 `INVALID_SCOPE` / `INVALID_CONFIDENCE`
- `GET /api/closing/impact` — สรุปรายสาขาสำหรับใช้คุยก่อนตัดสิน คืน `branches[]` + `totals`
  - `cross_branch_people` / `cross_branch_minutes`: รายการของสาขานี้ที่อยู่ในกลุ่มชื่อตรงกันข้ามสาขา และนาทีของรายการนั้นในสาขานี้
  - `similar_people` / `similar_minutes`: เหมือนกัน สำหรับกลุ่มสะกดใกล้เคียงข้ามสาขา
  - `same_branch_groups` / `same_branch_extra_rows`: กลุ่มชื่อซ้ำในสาขา และจำนวนรายการที่เกินมา (= ใบประกาศที่จะซ้ำถ้าไม่รวม)
  - `blocked_people` / `blocked_days` / `blocked_minutes`: คนที่กรอกใน sheet ของสาขานี้แต่ไม่ถูกนับ
  - `registered_here_blocked_elsewhere_people` / `_minutes`: คนที่ลงทะเบียนที่สาขานี้แต่ไปกรอกที่สาขาอื่น
  - เป็นยอด "ที่เกี่ยวข้อง" ไม่ใช่ยอดที่จะย้าย — ยังไม่มีข้อตกลงว่ารวมแล้วนาทีอยู่สาขาใด
- `GET /api/closing/blocked` — คนที่กรอกใน Google Sheet ของสาขาหนึ่งแต่ sync ไม่นับ เพราะชื่อลงทะเบียนอยู่สาขาอื่น
  - `source = "table"`: อ่านจากตาราง `sync_blocked_rows` (ครบทุกแถว) ต่อรายการมี `days`, `minutes` (เฉพาะแถวที่ยังอยู่ใน sheet), `missing_days`, `missing_minutes` (แถวที่หายจาก sheet แล้ว), `first_date`, `last_date`, `registered_minutes`
  - `source = "sync_log"`: ตารางยังว่าง (ยังไม่มีรอบ sync หลังติดตั้ง) → ถอยไปอ่าน sync log `record_ind` ล่าสุดของแต่ละสาขา ได้เฉพาะ `blocked_rows` และอาจไม่ครบ (log เก็บ error สูงสุด 100 รายการต่อรอบ → `truncated_branches`)
- `GET /api/closing/export/{kind}` — CSV (UTF-8 BOM), `kind`: `branches` | `organizations` | `participants` | `duplicates` | `blocked` | `impact` | `certificates` | `date_issues` — อื่นๆ → 404 `UNKNOWN_EXPORT`
  - `participants`: หนึ่งแถวต่อหนึ่งรายการลงทะเบียน มี `minutes` (ตามระบบ), `minutes_in_window_capped`, `minutes_out_of_window`, `days_over_cap`, `duplicate_status`

### ตาราง `sync_blocked_rows` — แถวที่ถูกกันข้ามสาขาตอน sync (`ggs.py`)

`_sync_record_ind` ยังบังคับกฎ "1 คน = 1 สาขา" เหมือนเดิม: แถวที่ชื่อลงทะเบียนอยู่สาขาอื่น**ไม่ถูกนับเข้ายอด**และยังถูกรายงานเป็น error ใน sync log
สิ่งที่เพิ่ม: แถวเหล่านั้นถูกเก็บลง `sync_blocked_rows` เพื่อให้ตัดสินได้ตอนปิดโครงการ

- คีย์: `(branch_id, name_key, date)` — หลายแถวต่อวันรวมรอบแบบ OR (เช้า/กลางวัน/เย็น) เหมือน record ปกติ, `minutes` = จำนวนรอบ x 5
- ทุกรอบ sync ที่อ่าน sheet ของสาขาได้: แถวเดิมที่รอบนี้นับเข้ายอดได้แล้วจะถูกลบออก ส่วนแถวที่ไม่พบใน sheet **เก็บไว้** และลงเวลาใน `missing_since` (กลับมาเมื่อไรจะถูกล้าง)
- รายงาน/ผลรวมต้องแยกแถวที่ `missing_since IS NOT NULL` ออก: ถ้าสาขาแก้วันที่ใน sheet วันเดิมจะเป็นแถวที่หาย และวันใหม่เป็นอีกแถว
- บันทึกด้วย `INSERT … ON CONFLICT DO UPDATE` และล็อกรายสาขา → sync รายสาขาชนกับ sync อัตโนมัติได้โดยไม่ error
- ถ้าดึงหรืออ่าน sheet ไม่ได้ แถวเดิมของสาขานั้นคงอยู่
- สร้างตารางอัตโนมัติตอน API เริ่มทำงาน (`_ensure_sync_blocked_rows_table`) และใน `services/db/init/08-sync-blocked-rows.sql`

### ปิดโครงการ — การดำเนินการที่แก้ข้อมูล (`closing_actions.py`) — central admin เท่านั้น

การอนุมัติรวมคนซ้ำทำนอกระบบ ทุก action จึงบังคับ `reference` (ทำตามคำสั่ง/การแจ้งใด อย่างน้อย 3 ตัวอักษร) และบันทึกลงตาราง `closing_actions`

กติกาที่ตกลงแล้ว (19 ธ.ค. 2569)
- นาทีสำหรับใบประกาศ = ผลรวมรายวันแบบไม่เกิน `MAX_DAILY_MINUTES` ใช้กับทุกคน
- คนเดียวกันข้ามสาขา → **จับคู่** (ไม่ย้ายบันทึก ยอดรายสาขาไม่เปลี่ยน)
- ซ้ำในสาขาเดียวกัน → **รวม** (ย้ายบันทึกไปรายการหลัก)
- แถวที่ถูกกันตอน sync นับในใบประกาศของคนนั้น · ยังไม่เข้ายอดสาขาใด (รอตัดสิน)

จับคู่ (`person_links`)
- `GET /api/closing/links?include_cancelled=false` — กลุ่มที่จับคู่ไว้ + `combined_minutes`, `combined_minutes_capped`
- `POST /api/closing/links` `{participant_ids[2..10], reference, note?}` → 201 `{group_key, participant_ids, action_id}`
  - 400 `SAME_BRANCH_USE_MERGE` (สาขาเดียวกันและชื่อตรงกัน → ให้ใช้รวม) · 404 `PARTICIPANT_NOT_FOUND` · 409 `ALREADY_LINKED`
  - ใช้ได้ทั้งข้ามสาขา และในสาขาเดียวกันที่ชื่อสะกดไม่ตรงกัน (รวมไม่ได้)
- `POST /api/closing/links/{group_key}/cancel` `{reference, note?}` — ยกเลิก (ใส่ `cancelled_at` ไม่ลบแถว) · 404 `LINK_NOT_FOUND`

รวมซ้ำในสาขาเดียวกัน
- `POST /api/closing/same-branch-merge` `{participant_ids[2..10], keep_id?, reference?, note?, dry_run=true}`
  - `dry_run=true`: คืน `keep_id`, `merged_ids`, `records_moved`, `minutes_moved`, `same_day_overlaps` โดยไม่แก้ข้อมูล
  - `dry_run=false`: ต้องมี `reference` (400 `REFERENCE_REQUIRED`) · ย้าย `records.participant_id` ของรายการที่ถูกรวมไปรายการหลัก แล้วตั้งรายการนั้นเป็น `rejected`
  - **ไม่ลบและไม่แก้นาทีของบันทึกใด** → ยอดรวมและยอดสาขาเท่าเดิม · วันที่ซ้อนกันถูกจัดการด้วยเพดานต่อวันตอนคิดใบประกาศ
  - รายการหลักเริ่มต้น = มีรหัสสมาชิกก่อน แล้ว id สูงสุด (ตัวเดียวกับที่ sync เลือกเมื่อชื่อซ้ำ)
  - 400 `NOT_SAME_BRANCH` · 400 `NAME_MISMATCH` (ชื่อไม่ตรงกันตาม `normalize_name_key` ของ sync — ถ้ารวม sync รอบถัดไปจะสร้างรายการซ้ำขึ้นใหม่) · 409 `LOSER_IS_LINKED`
  - แถวใน `sync_blocked_rows` ของรายการที่ถูกรวมย้ายไปรายการหลักด้วย (ย้อนกลับพร้อมกัน)
  - หลังรวม วันเดียวกันอาจมีหลายใบ — sync เลือกใบที่อนุมัติแล้วและมีรอบครบก่อน ยอดรวมจึงไม่เพิ่มเอง

ประวัติและการย้อน
- `GET /api/closing/actions?limit=200` — `action`: `link_create` | `link_cancel` | `same_branch_merge` | `same_branch_merge_undo` · `detail` มีเฉพาะรหัส ไม่มีชื่อคน
- `POST /api/closing/actions/{id}/undo` `{reference, note?}` — ย้อนได้เฉพาะ `same_branch_merge`: ย้ายบันทึกกลับเฉพาะที่ยังอยู่กับรายการหลัก และคืนสถานะ `approved` · 400 `NOT_UNDOABLE` · 409 `ALREADY_UNDONE`
  - ถ้ารายการหลักถูกรวมต่อไปอีก ต้องย้อนใบหลังก่อน → 409 `UNDO_LATER_MERGE_FIRST`

ส่งออกสำหรับใบประกาศ
- `GET /api/closing/export/certificates` — หนึ่งแถวต่อหนึ่งคน (กลุ่มที่จับคู่ = คนเดียว ใช้ชื่อของรายการที่มีนาทีมากสุด)
  - `certificate_minutes` (ไม่เกินเพดานต่อวัน รวมแถวที่ถูกกัน), `minutes_before_cap`, `blocked_minutes_included`, `days_over_cap`, `minutes_out_of_window`, `linked_registrations`, `branch_ids`, `participant_ids`
  - `unresolved_duplicate`: ชื่อซ้ำที่ยังไม่ได้จับคู่/รวม — ถ้าปล่อยไว้คนเดียวกันจะได้มากกว่า 1 แถว
  - แถวที่ถูกกันตอน sync นับเฉพาะที่ยังอยู่ใน sheet (`missing_since IS NULL`)
- `GET /api/closing/duplicates` เพิ่ม `link_group_key` (กลุ่มและรายการ) และ `mergeable` ต่อกลุ่ม

ตาราง (`services/db/init/09-closing-actions.sql` + สร้างอัตโนมัติตอน API เริ่ม)
- `person_links(group_key, participant_id, reference, note, created_by, created_at, cancelled_at, cancelled_by)` — unique `participant_id` เฉพาะแถวที่ยังไม่ยกเลิก
- `closing_actions(action, reference, note, detail JSONB, created_by, created_at, undone_at, undone_by)`

### ปิดโครงการ — การอ่านวันที่ที่กรอกปีผิดรูปแบบ (`closing.py`)

ทุกตัวเลขของเมนูปิดโครงการอ่านวันที่ผ่านการแปลงปี: ปี พ.ศ. เต็ม (`START_DATE.year + 543`), พ.ศ. 2 หลัก และ ค.ศ. 2 หลัก → `START_DATE.year` (วัน/เดือนคงเดิม)

- **ไม่แก้ `records.date`** — แปลงเฉพาะตอนอ่าน เพราะ sync อ่านปีเดิมจาก sheet ทุกรอบ ถ้าแก้ค่าที่เก็บไว้ sync จะสร้างบันทึกซ้ำ
- ผล: บันทึกที่กรอกปีเป็น พ.ศ. ถูกนับเป็นวันเดียวกับบันทึกปีที่ถูกต้องของวันนั้น เพดานต่อวันจึงตัดได้
- readiness: `year_as_buddhist_era` (info — แปลงให้แล้ว), `out_of_window_dates` (warning — หลังแปลงยังอยู่นอกช่วง ต้องแก้ทีละใบ), `over_daily_cap` คิดจากวันที่หลังแปลง
- `duplicate_individual_records` นับเฉพาะคน+วัน+นาทีเดียวกันมากกว่า 1 ใบ **ในวันที่ยอดรวมเกินเพดาน** (หลายใบในวันที่ไม่เกินเพดาน = คนละรอบ ไม่ใช่ซ้ำ)
- export `certificates` เพิ่มคอลัมน์ `minutes_year_fixed` · export ใหม่ `date_issues` (รหัสบันทึก สาขา วันที่ที่เก็บไว้ — ไม่มีชื่อคน)
- dashboard และ `/api/stats/*` ไม่ถูกแตะ ยังอ่านวันที่ตามที่เก็บไว้

### ปิดโครงการ — สถานะปิดรับข้อมูล (`closing_state.py`, `closing_actions.py`)

สถานะอ่านจาก `closing_actions` ใบล่าสุดของ `project_close` / `project_reopen` (ไม่มีตารางใหม่) ค่าเริ่มต้น = เปิด

- `GET /api/closing/state` → `{closed, since, by, reference}`
- `POST /api/closing/state/close` `{reference, note?}` · `POST /api/closing/state/reopen` `{reference, note?}` — central admin · 409 `STATE_UNCHANGED` ถ้าอยู่ในสถานะนั้นแล้ว
- เมื่อปิด:
  - `POST /api/records`, `POST /api/records/import`, `DELETE /api/ggs/branch/{id}/records` → 409 `PROJECT_CLOSED`
  - `_sync_record_ind` และ `sync_all_record_ind` คืน `status: "skip"` (รวม auto-sync และปุ่ม sync ด้วยมือ)
  - ยังทำได้: อนุมัติ/ปฏิเสธบันทึกที่ค้าง · ลงทะเบียนผู้เข้าร่วม/หน่วยงาน · จับคู่/รวม · ส่งออก
- การปิดไม่แก้และไม่ลบข้อมูลใด เปิดกลับได้
- ถ้าอ่านสถานะไม่ได้ (เช่น ตารางยังไม่ถูกสร้าง) ระบบถือว่า "เปิด" — ความผิดพลาดของฟีเจอร์นี้ต้องไม่ทำให้การบันทึกปกติหยุด
