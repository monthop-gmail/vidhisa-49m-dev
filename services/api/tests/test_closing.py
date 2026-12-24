"""Test: Project closing — readiness, duplicates, blocked, exports (read-only, central admin only)."""
import csv
import io
import uuid

import httpx

ENDPOINTS = [
    "/api/closing/summary",
    "/api/closing/readiness",
    "/api/closing/duplicates",
    "/api/closing/blocked",
    "/api/closing/impact",
    "/api/closing/export/branches",
]


def _name():
    return f"cl{uuid.uuid4().hex[:8]}"


def _alpha():
    """ชื่อสุ่มที่ไม่มีตัวเลข — การเทียบสะกดใกล้เคียงข้ามชื่อที่มีตัวเลข."""
    return "cl" + uuid.uuid4().hex[:10].translate(str.maketrans("0123456789", "ghijklmnop"))


def _participant(client, branch_id, first_name, last_name):
    r = client.post("/api/participants", json={
        "branch_id": branch_id, "first_name": first_name, "last_name": last_name, "privacy_accepted": True,
    })
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    assert client.patch(f"/api/participants/{pid}/approve").status_code == 200
    return pid


def _approved_record(client, branch_id, pid, minutes, date):
    r = client.post("/api/records", json={
        "type": "individual", "branch_id": branch_id, "name": _name(),
        "participant_id": pid, "minutes": minutes, "date": date,
    })
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    assert client.patch(f"/api/records/{rid}/approve", json={"approved_by": "test"}).status_code == 200
    return rid


class TestClosingAuth:
    def test_requires_login(self, base_url):
        with httpx.Client(base_url=base_url, timeout=10) as anon:
            for path in ENDPOINTS:
                assert anon.get(path).status_code == 401, path


class TestClosingSummary:
    def test_summary_shape(self, client):
        r = client.get("/api/closing/summary")
        assert r.status_code == 200
        data = r.json()
        assert data["target_minutes"] == 49_000_000
        assert data["deadline"] == "2026-12-31"
        parts = data["individual_minutes"] + data["branch_bulk_minutes"] + data["external_minutes"]
        assert parts == data["total_minutes"]

    def test_summary_matches_stats_total(self, client):
        total = client.get("/api/stats/total").json()["total_minutes"]
        assert client.get("/api/closing/summary").json()["total_minutes"] == total


class TestClosingReadiness:
    def test_readiness_checks(self, client):
        r = client.get("/api/closing/readiness")
        assert r.status_code == 200
        data = r.json()
        keys = {c["key"] for c in data["checks"]}
        assert {
            "pending_records", "out_of_window_dates", "over_daily_cap",
            "duplicate_people_cross_branch", "duplicate_people_same_branch", "blocked_cross_branch",
        } <= keys
        for c in data["checks"]:
            assert c["count"] >= 0
            assert c["severity"] in ("ok", "blocker", "warning", "decision", "info")
            if c["count"] == 0:
                assert c["severity"] == "ok"

    def test_pending_record_blocks_closing(self, client):
        pid = _participant(client, "B021", _name(), _name())
        r = client.post("/api/records", json={
            "type": "individual", "branch_id": "B021", "name": _name(),
            "participant_id": pid, "minutes": 5, "date": "2026-06-01",
        })
        assert r.status_code == 201
        data = client.get("/api/closing/readiness").json()
        pending = next(c for c in data["checks"] if c["key"] == "pending_records")
        assert pending["count"] >= 1
        assert pending["severity"] == "blocker"
        assert data["ready"] is False

    def test_out_of_window_date_counted(self, client):
        before = client.get("/api/closing/readiness").json()
        n0 = next(c for c in before["checks"] if c["key"] == "out_of_window_dates")["count"]
        pid = _participant(client, "B021", _name(), _name())
        _approved_record(client, "B021", pid, 5, "2025-06-01")
        after = client.get("/api/closing/readiness").json()
        n1 = next(c for c in after["checks"] if c["key"] == "out_of_window_dates")["count"]
        assert n1 == n0 + 1


class TestClosingYearNormalization:
    def test_buddhist_year_counts_as_same_day(self, client):
        ready0 = {c["key"]: c for c in client.get("/api/closing/readiness").json()["checks"]}
        fn = _alpha()
        pid = _participant(client, "B025", fn, _alpha())
        for _ in range(3):
            _approved_record(client, "B025", pid, 5, "2026-07-10")
        be_id = _approved_record(client, "B025", pid, 5, "2569-07-10")  # วันเดียวกัน กรอกปีเป็น พ.ศ.
        typo_id = _approved_record(client, "B025", pid, 5, "2025-07-11")  # ปีพิมพ์ผิด แปลงอัตโนมัติไม่ได้

        text = client.get("/api/closing/export/certificates").content[3:].decode("utf-8")
        row = next(r for r in csv.DictReader(io.StringIO(text)) if r["first_name"] == fn)
        assert int(row["minutes_before_cap"]) == 25
        assert int(row["certificate_minutes"]) == 20  # 15 (วันที่ 10 รวมใบปี พ.ศ. แล้วตัดเพดาน) + 5 (ใบปีผิด นับเป็นอีกวัน)
        assert int(row["minutes_year_fixed"]) == 5
        assert int(row["minutes_out_of_window"]) == 5
        assert int(row["days_over_cap"]) == 1

        ready1 = {c["key"]: c for c in client.get("/api/closing/readiness").json()["checks"]}
        assert ready1["year_as_buddhist_era"]["count"] == ready0["year_as_buddhist_era"]["count"] + 1
        assert ready1["out_of_window_dates"]["count"] == ready0["out_of_window_dates"]["count"] + 1
        assert ready1["over_daily_cap"]["count"] == ready0["over_daily_cap"]["count"] + 1

        issues = client.get("/api/closing/export/date_issues").content[3:].decode("utf-8").splitlines()
        ids = {line.split(",")[0] for line in issues[1:]}
        assert str(typo_id) in ids and str(be_id) not in ids

    def test_two_sessions_same_day_are_not_duplicates(self, client):
        before = {c["key"]: c for c in client.get("/api/closing/readiness").json()["checks"]}
        pid = _participant(client, "B025", _alpha(), _alpha())
        _approved_record(client, "B025", pid, 5, "2026-07-12")
        _approved_record(client, "B025", pid, 5, "2026-07-12")  # รอบที่สองของวัน รวม 10 นาที ไม่เกินเพดาน
        after = {c["key"]: c for c in client.get("/api/closing/readiness").json()["checks"]}
        assert after["duplicate_individual_records"]["count"] == before["duplicate_individual_records"]["count"]


class TestClosingDuplicates:
    def test_cross_branch_group_with_capped_total(self, client):
        fn, ln = _name(), _name()
        # สาขาที่สองกรอกคำนำหน้าติดในช่องชื่อ → ระบบลงทะเบียนมองเป็นคนละคน แต่ person_key ต้องจับได้
        p1 = _participant(client, "B021", fn, ln)
        p2 = _participant(client, "B022", f"นาย{fn}", ln)
        for _ in range(3):
            _approved_record(client, "B021", p1, 5, "2026-06-01")
        for _ in range(2):
            _approved_record(client, "B022", p2, 5, "2026-06-01")  # วันเดียวกัน → ซ้อน (รวม 25 นาที)
        _approved_record(client, "B022", p2, 5, "2026-06-02")

        r = client.get("/api/closing/duplicates", params={"scope": "cross_branch"})
        assert r.status_code == 200
        group = next(g for g in r.json()["groups"] if {m["participant_id"] for m in g["members"]} == {p1, p2})
        assert group["scope"] == "cross_branch"
        assert group["branch_ids"] == ["B021", "B022"]
        assert group["combined_minutes"] == 30
        assert group["overlap_days"] == 1
        assert group["combined_minutes_capped"] == 20  # วันซ้อนตัดที่เพดาน 15 + อีกวัน 5
        assert group["combined_days"] == 2

        same = client.get("/api/closing/duplicates", params={"scope": "same_branch"}).json()["groups"]
        assert all({m["participant_id"] for m in g["members"]} != {p1, p2} for g in same)

    def test_similar_spelling_group(self, client):
        base, ln = _alpha(), _alpha()
        # ต่างกัน 1 ตัวอักษรท้ายชื่อ → ไม่ใช่ exact แต่ต้องขึ้นใน similar
        p1 = _participant(client, "B021", base + "x", ln)
        p2 = _participant(client, "B022", base + "y", ln)
        _approved_record(client, "B021", p1, 5, "2026-06-03")

        exact = client.get("/api/closing/duplicates", params={"confidence": "exact"}).json()["groups"]
        assert all(g["confidence"] == "exact" for g in exact)
        assert all(not ({p1, p2} <= {m["participant_id"] for m in g["members"]}) for g in exact)

        similar = client.get("/api/closing/duplicates", params={"confidence": "similar"}).json()["groups"]
        group = next(g for g in similar if {m["participant_id"] for m in g["members"]} == {p1, p2})
        assert group["confidence"] == "similar"
        assert group["scope"] == "cross_branch"
        assert group["combined_minutes"] == 5

    def test_digit_only_difference_is_not_similar(self, client):
        base, ln = _alpha(), _alpha()
        p1 = _participant(client, "B021", f"{base}ตัวเลือก 43", ln)
        p2 = _participant(client, "B022", f"{base}ตัวเลือก 44", ln)
        similar = client.get("/api/closing/duplicates", params={"confidence": "similar"}).json()["groups"]
        assert all(not ({p1, p2} <= {m["participant_id"] for m in g["members"]}) for g in similar)

    def test_invalid_confidence(self, client):
        r = client.get("/api/closing/duplicates", params={"confidence": "nope"})
        assert r.status_code == 400
        assert r.json()["detail"]["error"] == "INVALID_CONFIDENCE"

    def test_invalid_scope(self, client):
        r = client.get("/api/closing/duplicates", params={"scope": "nope"})
        assert r.status_code == 400
        assert r.json()["detail"]["error"] == "INVALID_SCOPE"


class TestClosingImpact:
    def test_impact_counts_cross_branch_people(self, client):
        before = {b["branch_id"]: b for b in client.get("/api/closing/impact").json()["branches"]}
        fn, ln = _name(), _name()
        p1 = _participant(client, "B023", fn, ln)
        _participant(client, "B024", f"นาย{fn}", ln)
        _approved_record(client, "B023", p1, 5, "2026-06-04")

        data = client.get("/api/closing/impact").json()
        after = {b["branch_id"]: b for b in data["branches"]}
        for bid, minutes in (("B023", 5), ("B024", 0)):
            prev = before.get(bid, {"cross_branch_people": 0, "cross_branch_minutes": 0})
            assert after[bid]["cross_branch_people"] == prev["cross_branch_people"] + 1
            assert after[bid]["cross_branch_minutes"] == prev["cross_branch_minutes"] + minutes
        assert data["count"] == len(data["branches"])
        assert data["totals"]["cross_branch_people"] == sum(b["cross_branch_people"] for b in data["branches"])


class TestClosingBlocked:
    def test_blocked_shape(self, client):
        r = client.get("/api/closing/blocked")
        assert r.status_code == 200
        data = r.json()
        assert data["count"] == len(data["items"])
        assert data["source"] in ("table", "sync_log")
        assert isinstance(data["truncated_branches"], list)
        for item in data["items"]:
            assert {"name", "sheet_branch_id", "registered_branch_id", "blocked_rows", "days", "minutes"} <= set(item)
            if data["source"] == "table":
                assert item["days"] + item["missing_days"] >= 1
                assert item["days"] * 5 <= item["minutes"] <= item["days"] * 15

    def test_blocked_export_columns(self, client):
        header = client.get("/api/closing/export/blocked").content[3:].decode("utf-8").splitlines()[0]
        assert header.split(",") == [
            "name", "sheet_branch_id", "sheet_branch_name", "registered_branch_id", "registered_branch_name",
            "blocked_rows", "days", "minutes", "first_date", "last_date", "registered_minutes", "synced_at",
            "missing_days", "missing_minutes",
        ]


class TestClosingExport:
    def test_exports_are_csv_with_bom(self, client):
        expected = {
            "branches": "branch_id",
            "organizations": "org_id",
            "participants": "participant_id",
            "duplicates": "group_no",
            "blocked": "name",
            "impact": "branch_id",
            "certificates": "prefix",
            "date_issues": "record_id",
        }
        for kind, first_col in expected.items():
            r = client.get(f"/api/closing/export/{kind}")
            assert r.status_code == 200, kind
            assert r.headers["content-type"].startswith("text/csv")
            assert r.content.startswith(b"\xef\xbb\xbf"), kind
            assert r.content[3:].decode("utf-8").splitlines()[0].split(",")[0] == first_col

    def test_participants_export_has_duplicate_status(self, client):
        fn, ln = _name(), _name()
        _participant(client, "B021", fn, ln)
        _participant(client, "B022", f"นาง{fn}", ln)
        lines = client.get("/api/closing/export/participants").content[3:].decode("utf-8").splitlines()
        assert lines[0].endswith("duplicate_status")
        rows = [ln_ for ln_ in lines if fn in ln_]
        assert len(rows) == 2
        assert all(row.endswith("ข้ามสาขา") for row in rows)

    def test_unknown_export(self, client):
        r = client.get("/api/closing/export/nope")
        assert r.status_code == 404
        assert r.json()["detail"]["error"] == "UNKNOWN_EXPORT"
