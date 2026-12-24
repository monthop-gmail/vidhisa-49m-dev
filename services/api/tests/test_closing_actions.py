"""Test: Project closing actions — จับคู่ข้ามสาขา, รวมซ้ำในสาขา, ย้อน, ประวัติ, รายชื่อสำหรับใบประกาศ."""
import csv
import io
import uuid

import httpx


def _alpha():
    return "ca" + uuid.uuid4().hex[:10].translate(str.maketrans("0123456789", "ghijklmnop"))


def _participant(client, branch_id, first_name, last_name):
    r = client.post("/api/participants", json={
        "branch_id": branch_id, "first_name": first_name, "last_name": last_name, "privacy_accepted": True,
    })
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    assert client.patch(f"/api/participants/{pid}/approve").status_code == 200
    return pid


def _rename(client, pid, branch_id, first_name, last_name):
    r = client.put(f"/api/participants/{pid}", json={
        "branch_id": branch_id, "first_name": first_name, "last_name": last_name, "privacy_accepted": True,
    })
    assert r.status_code == 200, r.text


def _record(client, branch_id, pid, date):
    r = client.post("/api/records", json={
        "type": "individual", "branch_id": branch_id, "name": _alpha(),
        "participant_id": pid, "minutes": 5, "date": date,
    })
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    assert client.patch(f"/api/records/{rid}/approve", json={"approved_by": "test"}).status_code == 200
    return rid


def _certificates(client):
    text = client.get("/api/closing/export/certificates").content[3:].decode("utf-8")
    return list(csv.DictReader(io.StringIO(text)))


def _cross_branch_pair(client):
    """คนเดียวกัน 2 สาขา: B005 ครบ 15 นาทีวันที่ 1, B006 10 นาทีวันที่ 1 + 5 นาทีวันที่ 2."""
    fn, ln = _alpha(), _alpha()
    p1 = _participant(client, "B021", fn, ln)
    p2 = _participant(client, "B022", f"นาย{fn}", ln)
    for _ in range(3):
        _record(client, "B021", p1, "2026-07-01")
    for _ in range(2):
        _record(client, "B022", p2, "2026-07-01")
    _record(client, "B022", p2, "2026-07-02")
    return fn, p1, p2


def _same_branch_pair(client):
    """ชื่อซ้ำในสาขาเดียว (สร้างคนละชื่อแล้วแก้ให้ตรงกัน เพราะ API กันชื่อซ้ำตอนสร้าง)."""
    fn, ln = _alpha(), _alpha()
    p1 = _participant(client, "B023", fn, ln)
    p2 = _participant(client, "B023", fn + "zz", ln)
    _rename(client, p2, "B023", fn, ln)
    _record(client, "B023", p1, "2026-07-03")
    _record(client, "B023", p2, "2026-07-03")
    _record(client, "B023", p2, "2026-07-04")
    return fn, p1, p2


class TestClosingActionsAuth:
    def test_requires_login(self, base_url):
        with httpx.Client(base_url=base_url, timeout=10) as anon:
            assert anon.get("/api/closing/links").status_code == 401
            assert anon.get("/api/closing/actions").status_code == 401
            assert anon.post("/api/closing/links", json={"participant_ids": [1, 2], "reference": "xxx"}).status_code == 401
            assert anon.post("/api/closing/same-branch-merge", json={"participant_ids": [1, 2]}).status_code == 401


class TestPersonLinks:
    def test_link_makes_one_certificate_row_capped(self, client):
        fn, p1, p2 = _cross_branch_pair(client)
        before = [r for r in _certificates(client) if fn in r["first_name"]]
        assert sorted(int(r["certificate_minutes"]) for r in before) == [15, 15]
        total_before = client.get("/api/closing/summary").json()["total_minutes"]

        r = client.post("/api/closing/links", json={"participant_ids": [p1, p2], "reference": "ทดสอบ: แจ้งทางไลน์"})
        assert r.status_code == 201, r.text
        group_key = r.json()["group_key"]

        after = [r for r in _certificates(client) if fn in r["first_name"]]
        assert len(after) == 1
        row = after[0]
        assert int(row["certificate_minutes"]) == 20  # วันที่ 1 ตัดที่ 15 + วันที่ 2 อีก 5
        assert int(row["minutes_before_cap"]) == 30
        assert int(row["days_over_cap"]) == 1
        assert row["linked_registrations"] == "2"
        assert row["branch_ids"] == "B021 B022"
        assert row["unresolved_duplicate"] == ""
        # จับคู่ไม่แตะยอดรวม
        assert client.get("/api/closing/summary").json()["total_minutes"] == total_before

        groups = client.get("/api/closing/duplicates", params={"scope": "cross_branch"}).json()["groups"]
        group = next(g for g in groups if {m["participant_id"] for m in g["members"]} == {p1, p2})
        assert group["link_group_key"] == group_key

        listed = client.get("/api/closing/links").json()["groups"]
        mine = next(g for g in listed if g["group_key"] == group_key)
        assert mine["combined_minutes"] == 30 and mine["combined_minutes_capped"] == 20

        # ซ้ำ → 409
        again = client.post("/api/closing/links", json={"participant_ids": [p1, p2], "reference": "ซ้ำอีกครั้ง"})
        assert again.status_code == 409
        assert again.json()["detail"]["error"] == "ALREADY_LINKED"

        # ยกเลิก → กลับเป็น 2 แถว และมีธงชื่อซ้ำที่ยังไม่จัดการ
        c = client.post(f"/api/closing/links/{group_key}/cancel", json={"reference": "ทดสอบยกเลิก"})
        assert c.status_code == 200
        back = [r for r in _certificates(client) if fn in r["first_name"]]
        assert len(back) == 2
        assert all(r["unresolved_duplicate"] == "ข้ามสาขา" for r in back)
        assert client.post(f"/api/closing/links/{group_key}/cancel", json={"reference": "ยกเลิกซ้ำ"}).status_code == 404

    def test_link_validation(self, client):
        _fn, p1, p2 = _cross_branch_pair(client)
        no_ref = client.post("/api/closing/links", json={"participant_ids": [p1, p2]})
        assert no_ref.status_code == 422
        one = client.post("/api/closing/links", json={"participant_ids": [p1, p1], "reference": "รายการเดียว"})
        assert one.status_code == 400
        missing = client.post("/api/closing/links", json={"participant_ids": [p1, 99999999], "reference": "ไม่มีรหัสนี้"})
        assert missing.status_code == 404
        assert missing.json()["detail"]["error"] == "PARTICIPANT_NOT_FOUND"

    def test_same_branch_same_name_must_use_merge(self, client):
        _fn, p1, p2 = _same_branch_pair(client)
        r = client.post("/api/closing/links", json={"participant_ids": [p1, p2], "reference": "ควรใช้รวมในสาขา"})
        assert r.status_code == 400
        assert r.json()["detail"]["error"] == "SAME_BRANCH_USE_MERGE"


class TestSameBranchMerge:
    def test_dry_run_merge_undo(self, client):
        fn, p1, p2 = _same_branch_pair(client)
        total_before = client.get("/api/closing/summary").json()["total_minutes"]
        body = {"participant_ids": [p1, p2]}

        # dry run (ค่าเริ่มต้น) — ไม่แก้ข้อมูล
        dry = client.post("/api/closing/same-branch-merge", json=body)
        assert dry.status_code == 200, dry.text
        d = dry.json()
        assert d["dry_run"] is True
        assert d["keep_id"] == p2  # ไม่มีรหัสสมาชิกทั้งคู่ → id สูงสุด (ตัวที่ sync เลือก)
        assert d["merged_ids"] == [p1]
        assert d["records_moved"] == 1 and d["minutes_moved"] == 5 and d["same_day_overlaps"] == 1
        assert client.get(f"/api/participants/{p1}").json()["status"] == "approved"

        # รวมจริงต้องมี reference
        no_ref = client.post("/api/closing/same-branch-merge", json={**body, "dry_run": False})
        assert no_ref.status_code == 400
        assert no_ref.json()["detail"]["error"] == "REFERENCE_REQUIRED"

        done = client.post("/api/closing/same-branch-merge", json={**body, "dry_run": False, "reference": "ทดสอบรวม"})
        assert done.status_code == 200, done.text
        action_id = done.json()["action_id"]
        assert client.get(f"/api/participants/{p1}").json()["status"] == "rejected"
        assert client.get("/api/closing/summary").json()["total_minutes"] == total_before  # ไม่ลบ/ไม่แก้นาที

        rows = [r for r in _certificates(client) if r["first_name"] == fn]
        assert len(rows) == 1
        assert int(rows[0]["minutes_before_cap"]) == 15 and int(rows[0]["certificate_minutes"]) == 15
        assert rows[0]["unresolved_duplicate"] == ""

        actions = client.get("/api/closing/actions").json()["actions"]
        logged = next(a for a in actions if a["id"] == action_id)
        assert logged["action"] == "same_branch_merge" and logged["can_undo"] is True
        assert logged["detail"]["records_moved"] == 1 and "moved_records" not in logged["detail"]

        # ย้อน
        undo = client.post(f"/api/closing/actions/{action_id}/undo", json={"reference": "ทดสอบย้อน"})
        assert undo.status_code == 200, undo.text
        assert undo.json()["records_restored"] == 1
        assert client.get(f"/api/participants/{p1}").json()["status"] == "approved"
        assert len([r for r in _certificates(client) if r["first_name"] == fn]) == 2
        assert client.get("/api/closing/summary").json()["total_minutes"] == total_before
        twice = client.post(f"/api/closing/actions/{action_id}/undo", json={"reference": "ย้อนซ้ำ"})
        assert twice.status_code == 409

    def test_undo_must_go_in_reverse_order(self, client):
        """รวม A→B แล้ว B→C: ต้องย้อนใบหลังก่อน ไม่อย่างนั้นบันทึกของ A จะค้างอยู่ผิดคน."""
        fn, a, b = _same_branch_pair(client)
        ln = client.get(f"/api/participants/{a}").json()["last_name"]
        first = client.post("/api/closing/same-branch-merge", json={
            "participant_ids": [a, b], "keep_id": b, "dry_run": False, "reference": "รวมใบแรก",
        }).json()["action_id"]
        c = _participant(client, "B023", fn + "yy", ln)
        _rename(client, c, "B023", fn, ln)
        second = client.post("/api/closing/same-branch-merge", json={
            "participant_ids": [b, c], "keep_id": c, "dry_run": False, "reference": "รวมใบสอง",
        }).json()["action_id"]

        early = client.post(f"/api/closing/actions/{first}/undo", json={"reference": "ย้อนผิดลำดับ"})
        assert early.status_code == 409
        assert early.json()["detail"]["error"] == "UNDO_LATER_MERGE_FIRST"
        for action_id in (second, first):
            assert client.post(f"/api/closing/actions/{action_id}/undo", json={"reference": "ย้อน"}).status_code == 200
        assert [client.get(f"/api/participants/{p}").json()["total_records"] for p in (a, b, c)] == [1, 2, 0]

    def test_merge_refuses_other_branch_and_name_mismatch(self, client):
        _fn, p1, p2 = _cross_branch_pair(client)
        cross = client.post("/api/closing/same-branch-merge", json={"participant_ids": [p1, p2]})
        assert cross.status_code == 400
        assert cross.json()["detail"]["error"] == "NOT_SAME_BRANCH"

        a = _participant(client, "B024", _alpha(), _alpha())
        b = _participant(client, "B024", _alpha(), _alpha())
        diff = client.post("/api/closing/same-branch-merge", json={"participant_ids": [a, b]})
        assert diff.status_code == 400
        assert diff.json()["detail"]["error"] == "NAME_MISMATCH"

    def test_undo_only_for_merge(self, client):
        _fn, p1, p2 = _cross_branch_pair(client)
        link = client.post("/api/closing/links", json={"participant_ids": [p1, p2], "reference": "ทดสอบ undo"}).json()
        r = client.post(f"/api/closing/actions/{link['action_id']}/undo", json={"reference": "ไม่ควรย้อนได้"})
        assert r.status_code == 400
        assert r.json()["detail"]["error"] == "NOT_UNDOABLE"
        assert client.post("/api/closing/actions/99999999/undo", json={"reference": "ไม่มีรายการ"}).status_code == 404


class TestProjectState:
    def test_close_blocks_new_records_and_reopen_restores(self, client, base_url):
        with httpx.Client(base_url=base_url, timeout=10) as anon:
            assert anon.get("/api/closing/state").status_code == 401
            assert anon.post("/api/closing/state/close", json={"reference": "xxx"}).status_code == 401

        assert client.get("/api/closing/state").json()["closed"] is False
        pid = _participant(client, "B024", _alpha(), _alpha())
        payload = {
            "type": "individual", "branch_id": "B024", "name": _alpha(),
            "participant_id": pid, "minutes": 5, "date": "2026-07-20",
        }
        pending = client.post("/api/records", json=payload)
        assert pending.status_code == 201
        total_before = client.get("/api/closing/summary").json()["total_minutes"]

        assert client.post("/api/closing/state/close", json={"reference": "x"}).status_code == 422  # reference สั้นไป
        try:
            closed = client.post("/api/closing/state/close", json={"reference": "ทดสอบปิดรับข้อมูล"})
            assert closed.status_code == 200, closed.text
            state = client.get("/api/closing/state").json()
            assert state["closed"] is True and state["reference"] == "ทดสอบปิดรับข้อมูล"
            assert client.post("/api/closing/state/close", json={"reference": "ปิดซ้ำ"}).status_code == 409

            blocked = client.post("/api/records", json={**payload, "name": _alpha()})
            assert blocked.status_code == 409
            assert blocked.json()["detail"]["error"] == "PROJECT_CLOSED"

            # ยังอนุมัติบันทึกที่ค้างได้ และไม่มีข้อมูลใดถูกแก้จากการปิด
            ok = client.patch(f"/api/records/{pending.json()['id']}/approve", json={"approved_by": "test"})
            assert ok.status_code == 200
            assert client.get("/api/closing/summary").json()["total_minutes"] == total_before + 5
            assert client.get("/api/closing/export/certificates").status_code == 200
        finally:
            reopened = client.post("/api/closing/state/reopen", json={"reference": "ทดสอบเปิดกลับ"})
        assert reopened.status_code == 200, reopened.text
        assert client.get("/api/closing/state").json()["closed"] is False
        assert client.post("/api/closing/state/reopen", json={"reference": "เปิดซ้ำ"}).status_code == 409
        assert client.post("/api/records", json={**payload, "name": _alpha()}).status_code == 201

        actions = [a["action"] for a in client.get("/api/closing/actions").json()["actions"][:2]]
        assert actions == ["project_reopen", "project_close"]
