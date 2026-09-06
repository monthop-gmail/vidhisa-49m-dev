const FMT = new Intl.NumberFormat('th-TH');
const sortState = {}; // tableId → {col, asc}

// === HTML escape helper (กัน stored XSS จากชื่อ/ข้อมูลผู้ใช้) ===
function esc(v) {
    if (v === null || v === undefined) return '';
    return String(v)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

// === Detail modal ===

function closeDetailModal() {
    document.getElementById('detail-modal').style.display = 'none';
}

function _row(label, value) {
    if (value === null || value === undefined || value === '') return '';
    // auto-escape label + value (กัน XSS จากข้อมูลผู้ใช้)
    return `<tr><td style="padding:0.2rem 0.5rem; color:#666; white-space:nowrap;">${esc(label)}</td><td style="padding:0.2rem 0.5rem;"><b>${esc(value)}</b></td></tr>`;
}

async function showOrgDetail(orgId) {
    const modal = document.getElementById('detail-modal');
    const content = document.getElementById('detail-content');
    content.innerHTML = 'กำลังโหลด...';
    modal.style.display = 'block';
    try {
        const org = await (await fetch(`/api/organizations/${encodeURIComponent(orgId)}`)).json();
        // ใช้ backend filter (org_id) แทน fetch สาขาทั้งหมด → กัน records ขาดกรณีสาขาใหญ่
        const recs = await (await fetch(`/api/records?org_id=${encodeURIComponent(orgId)}&limit=5000`)).json();
        const myRecs = recs.sort((a,b) => (b.date||'').localeCompare(a.date||''));
        const recRows = myRecs.slice(0, 30).map(r =>
            `<tr><td>${esc(r.date)}</td><td>${esc(r.type)}</td><td>${FMT.format(r.minutes)}</td><td>${esc(r.status)}</td></tr>`
        ).join('');
        content.innerHTML = `
            <h2 style="margin-top:0">${esc(org.name)}</h2>
            <p style="color:#666;">${esc(org.id)} · ${esc(org.org_type || '')} · สาขา ${esc(org.branch_id || '-')}</p>
            <table style="border-collapse:collapse; margin-bottom:1rem;">
                ${_row('จังหวัด', [org.sub_district, org.district, org.province].filter(Boolean).join(' / ') || '-')}
                ${_row('Email', org.email)}
                ${_row('ผู้ประสานงาน', [org.contact_name, org.contact_phone, org.contact_line_id].filter(Boolean).join(' · '))}
                ${_row('ผู้เข้าร่วมสูงสุด', org.max_participants)}
                ${_row('ชาย/หญิง/ไม่ระบุ', `${org.gender_male ?? 0} / ${org.gender_female ?? 0} / ${org.gender_unspecified ?? 0}`)}
                ${_row('เข้าร่วม', `${org.enrolled_date || '-'} ถึง ${org.enrolled_until || '-'}`)}
                ${_row('สถานะ', org.status)}
                ${_row('นาทีรวม', FMT.format(org.total_minutes))}
                ${_row('รายการ', FMT.format(org.total_records))}
            </table>
            <h3 style="margin-bottom:0.3rem;">บันทึก (${myRecs.length} รายการ)</h3>
            <table style="width:100%; font-size:0.9rem;">
                <thead><tr><th>วันที่</th><th>ชนิด</th><th>นาที</th><th>สถานะ</th></tr></thead>
                <tbody>${recRows || '<tr><td colspan="4" style="color:#999;">ไม่มีรายการ</td></tr>'}</tbody>
            </table>
        `;
    } catch (e) {
        content.innerHTML = `<p style="color:#e53935;">โหลดไม่สำเร็จ: ${esc(String(e))}</p>`;
    }
}

async function showParticipantDetail(pid) {
    const modal = document.getElementById('detail-modal');
    const content = document.getElementById('detail-content');
    content.innerHTML = 'กำลังโหลด...';
    modal.style.display = 'block';
    try {
        const p = await (await fetch(`/api/participants/${pid}`)).json();
        // ใช้ backend filter (participant_id) แทน fetch สาขาทั้งหมด → กัน records ขาดกรณีสาขาใหญ่
        const recs = await (await fetch(`/api/records?participant_id=${pid}&limit=5000`)).json();
        const myRecs = recs.sort((a,b) => (b.date||'').localeCompare(a.date||''));
        const approved = myRecs.filter(r => r.status === 'approved');
        const totalMin = approved.reduce((s,r) => s + (r.minutes || 0), 0);
        const recRows = myRecs.map(r =>
            `<tr><td>${esc(r.date)}</td><td>${FMT.format(r.minutes)}</td><td>${[
                r.morning_male ? 'เช้า' : '',
                r.afternoon_male ? 'กลางวัน' : '',
                r.evening_male ? 'เย็น' : '',
            ].filter(Boolean).join(' · ')}</td><td>${esc(r.status)}</td></tr>`
        ).join('');
        content.innerHTML = `
            <h2 style="margin-top:0">${esc(p.prefix || '')}${esc(p.first_name)} ${esc(p.last_name)}</h2>
            <p style="color:#666;">ID ${esc(p.id)} · รหัส ${esc(p.member_code || '-')} · สาขา ${esc(p.branch_id)}</p>
            <table style="border-collapse:collapse; margin-bottom:1rem;">
                ${_row('เพศ', p.gender)}
                ${_row('อายุ', p.age)}
                ${_row('ที่อยู่', [p.sub_district, p.district, p.province].filter(Boolean).join(' / ') || '-')}
                ${_row('เบอร์ · Line', [p.phone, p.line_id].filter(Boolean).join(' · '))}
                ${_row('สมัคร', p.enrolled_date)}
                ${_row('สถานะ', p.status)}
                ${_row('นาทีรวม (approved)', FMT.format(totalMin))}
                ${_row('วันที่ปฏิบัติ', FMT.format(approved.length))}
            </table>
            <h3 style="margin-bottom:0.3rem;">บันทึกการปฏิบัติ (${myRecs.length} วัน)</h3>
            <table style="width:100%; font-size:0.9rem;">
                <thead><tr><th>วันที่</th><th>นาที</th><th>รอบ</th><th>สถานะ</th></tr></thead>
                <tbody>${recRows || '<tr><td colspan="4" style="color:#999;">ไม่มีรายการ</td></tr>'}</tbody>
            </table>
        `;
    } catch (e) {
        content.innerHTML = `<p style="color:#e53935;">โหลดไม่สำเร็จ: ${esc(String(e))}</p>`;
    }
}

document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') closeDetailModal();
});


function sortTable(tableId, colIndex) {
    const table = document.getElementById(tableId);
    const tbody = table.querySelector('tbody');
    const rows = [...tbody.querySelectorAll('tr')];
    const prev = sortState[tableId];
    const asc = prev && prev.col === colIndex ? !prev.asc : true;
    sortState[tableId] = {col: colIndex, asc};

    rows.sort((a, b) => {
        const aVal = a.cells[colIndex]?.textContent?.trim() || '';
        const bVal = b.cells[colIndex]?.textContent?.trim() || '';
        const aNum = parseFloat(aVal), bNum = parseFloat(bVal);
        if (!isNaN(aNum) && !isNaN(bNum)) return asc ? aNum - bNum : bNum - aNum;
        return asc ? aVal.localeCompare(bVal, 'th') : bVal.localeCompare(aVal, 'th');
    });

    tbody.innerHTML = '';
    rows.forEach(r => tbody.appendChild(r));
}
const PAGE_SIZE = 50;
let branchMode = false;

// Pagination state
let participantOffset = 0;
let bulkRecordOffset = 0;
let indRecordOffset = 0;

// === Toggle checkbox ===
function toggleCb(headerCb, cbClass) {
    document.querySelectorAll('.' + cbClass).forEach(c => c.checked = headerCb.checked);
}

function getCheckedIds(cbClass) {
    return [...document.querySelectorAll('.' + cbClass + ':checked')].map(c => c.value);
}

// === Pending Organizations ===
async function loadPendingOrgs() {
    try {
        const res = await fetch('/api/organizations');
        let data = await res.json();
        data = data.filter(o => o.status === 'pending' || !o.status);
        if (branchMode) data = data.filter(o => o.branch_id === getBranchContext());
        const tbody = document.querySelector('#pending-org-table tbody');
        const empty = document.getElementById('pending-org-empty');
        const count = document.getElementById('pending-org-count');
        const btn = document.getElementById('btn-approve-org');
        tbody.innerHTML = '';
        count.textContent = `(${data.length})`;
        if (data.length === 0) { empty.style.display = 'block'; if (btn) btn.style.display = 'none'; return; }
        empty.style.display = 'none';
        if (btn) btn.style.display = 'inline-block';
        data.forEach(o => {
            tbody.innerHTML += `<tr>
                <td><input type="checkbox" class="pending-org-cb" value="${esc(o.id)}"></td>
                <td>${esc(o.id)}</td><td>${esc(o.name)}</td><td>${esc(o.org_type || '-')}</td><td>${esc(o.branch_id || '-')}</td>
                <td><button class="btn-approve" onclick="approveOne('org','${esc(o.id)}')">อนุมัติ</button>
                <button class="btn-reject" onclick="rejectOne('org','${esc(o.id)}')">ปฏิเสธ</button></td></tr>`;
        });
    } catch (e) { console.error('pending org error:', e); }
}

// === Pending Participants ===
async function loadPendingParticipants() {
    try {
        const bid = branchMode ? getBranchContext() : '';
        const url = bid ? `/api/participants?branch_id=${bid}&limit=200` : '/api/participants?limit=200';
        const res = await fetch(url);
        let data = await res.json();
        data = data.filter(p => p.status === 'pending' || !p.status);
        const tbody = document.querySelector('#pending-p-table tbody');
        const empty = document.getElementById('pending-p-empty');
        const count = document.getElementById('pending-p-count');
        const btn = document.getElementById('btn-approve-p');
        tbody.innerHTML = '';
        count.textContent = `(${data.length})`;
        if (data.length === 0) { empty.style.display = 'block'; if (btn) btn.style.display = 'none'; return; }
        empty.style.display = 'none';
        if (btn) btn.style.display = 'inline-block';
        data.forEach(p => {
            tbody.innerHTML += `<tr>
                <td><input type="checkbox" class="pending-p-cb" value="${esc(p.id)}"></td>
                <td>${esc(p.id)}</td><td>${esc(p.first_name)}</td><td>${esc(p.last_name)}</td><td>${esc(p.branch_id)}</td>
                <td><button class="btn-approve" onclick="approveOne('participant',${esc(p.id)})">อนุมัติ</button>
                <button class="btn-reject" onclick="rejectOne('participant',${esc(p.id)})">ปฏิเสธ</button></td></tr>`;
        });
    } catch (e) { console.error('pending participant error:', e); }
}

// === Pending Records ===
async function loadPending() {
    const branchId = branchMode ? getBranchContext() : document.getElementById('branch-select').value;
    if (!branchId) return;

    try {
        const res = await fetch(`/api/branch/${branchId}/pending`);
        const data = await res.json();
        const tbody = document.querySelector('#pending-table tbody');
        const empty = document.getElementById('pending-empty');
        const count = document.getElementById('pending-count');
        const btn = document.getElementById('btn-approve-all');
        tbody.innerHTML = '';
        count.textContent = `(${data.length})`;
        if (data.length === 0) { empty.style.display = 'block'; if (btn) btn.style.display = 'none'; return; }
        empty.style.display = 'none';
        if (btn) btn.style.display = 'inline-block';
        data.forEach(r => {
            const flags = (r.flags || []).map(f => `<span class="flag-badge">${esc(f)}</span>`).join(' ');
            tbody.innerHTML += `<tr>
                <td><input type="checkbox" class="pending-rec-cb" value="${esc(r.id)}"></td>
                <td>${esc(r.id)}</td><td>${esc(r.type)}</td><td>${esc(r.name)}</td><td>${esc(r.minutes)}</td>
                <td>${esc(r.date)}</td><td>${flags}</td>
                <td><button class="btn-approve" onclick="approveOne('record',${esc(r.id)})">อนุมัติ</button>
                <button class="btn-reject" onclick="rejectOne('record',${esc(r.id)})">ปฏิเสธ</button></td></tr>`;
        });
    } catch (e) { console.error('pending error:', e); }
}

// === Approve / Reject single ===
const API_MAP = {
    org: { approve: id => `/api/organizations/${id}/approve`, reject: id => `/api/organizations/${id}/reject` },
    participant: { approve: id => `/api/participants/${id}/approve`, reject: id => `/api/participants/${id}/reject` },
    record: { approve: id => `/api/records/${id}/approve`, reject: id => `/api/records/${id}/reject` },
};

async function approveOne(type, id) {
    const body = type === 'record' ? JSON.stringify({approved_by: 'สาขา Admin'}) : '{}';
    await fetch(API_MAP[type].approve(id), { method: 'PATCH', headers: {'Content-Type': 'application/json'}, body });
    refreshPending();
}

async function rejectOne(type, id) {
    const reason = type === 'record' ? prompt('เหตุผลที่ปฏิเสธ:') : prompt('เหตุผล:');
    if (reason === null) return;
    const body = type === 'record' ? JSON.stringify({reason}) : '{}';
    await fetch(API_MAP[type].reject(id), { method: 'PATCH', headers: {'Content-Type': 'application/json'}, body });
    refreshPending();
}

// === Approve selected batch ===
async function approveAllType(type) {
    const cbClass = type === 'org' ? 'pending-org-cb' : type === 'participant' ? 'pending-p-cb' : 'pending-rec-cb';
    const ids = getCheckedIds(cbClass);
    if (ids.length === 0) { alert('กรุณาเลือกรายการ'); return; }
    if (!confirm(`อนุมัติ ${ids.length} รายการ?`)) return;

    let success = 0;
    for (const id of ids) {
        try {
            const body = type === 'record' ? JSON.stringify({approved_by: 'สาขา Admin'}) : '{}';
            const res = await fetch(API_MAP[type].approve(id), { method: 'PATCH', headers: {'Content-Type': 'application/json'}, body });
            if (res.ok) success++;
        } catch (e) { console.error(`approve ${type} ${id} error:`, e); }
    }
    alert(`อนุมัติสำเร็จ ${success}/${ids.length}`);
    refreshPending();
}

function refreshPending() {
    loadPendingOrgs();
    loadPendingParticipants();
    loadPending();
}

// approve/reject ใช้ approveOne/rejectOne แทน

async function loadOrganizations() {
    try {
        const res = await fetch('/api/organizations');
        let data = await res.json();
        if (branchMode) {
            data = data.filter(o => o.branch_id === getBranchContext());
        }
        const tbody = document.querySelector('#org-table tbody');
        tbody.innerHTML = '';
        data.forEach(o => {
            tbody.innerHTML += `<tr style="cursor:pointer" onclick="showOrgDetail('${esc(o.id)}')">
                <td>${esc(o.id)}</td><td>${esc(o.name)}</td><td>${esc(o.org_type || '-')}</td>
                <td>${esc(o.province || '-')}</td>
                <td>${esc(o.gender_male ?? '-')}</td><td>${esc(o.gender_female ?? '-')}</td><td>${esc(o.gender_unspecified ?? '-')}</td>
                <td>${FMT.format(o.total_minutes)}</td><td>${FMT.format(o.total_records)}</td></tr>`;
        });
    } catch (e) { console.error('org error:', e); }
}

async function loadBranchTable() {
    try {
        const res = await fetch('/api/branches');
        const data = await res.json();
        const tbody = document.querySelector('#branch-table tbody');
        tbody.innerHTML = '';
        data.forEach(b => {
            tbody.innerHTML += `<tr>
                <td>${esc(b.id)}</td><td>${esc(b.name)}</td><td>${esc(b.group_id || '-')}</td>
                <td>${esc(b.province)}</td><td>${esc(b.admin_name || '-')}</td>
                <td>${FMT.format(b.total_minutes)}</td><td>${FMT.format(b.total_records)}</td></tr>`;
        });
    } catch (e) { console.error('branch table error:', e); }
}

async function loadParticipants(append) {
    try {
        if (!append) participantOffset = 0;
        const branchId = branchMode ? getBranchContext() : '';
        const url = branchId
            ? `/api/participants?branch_id=${branchId}&limit=${PAGE_SIZE}&offset=${participantOffset}`
            : `/api/participants?limit=${PAGE_SIZE}&offset=${participantOffset}`;
        const res = await fetch(url);
        const data = await res.json();
        const tbody = document.querySelector('#participant-table tbody');
        const empty = document.getElementById('participant-empty');
        const count = document.getElementById('participant-count');
        const moreBtn = document.getElementById('participant-more');

        if (!append) tbody.innerHTML = '';
        count.textContent = '';

        if (data.length === 0 && participantOffset === 0) {
            empty.style.display = 'block';
            if (moreBtn) moreBtn.style.display = 'none';
            return;
        }
        empty.style.display = 'none';

        data.forEach(p => {
            tbody.innerHTML += `<tr style="cursor:pointer" onclick="showParticipantDetail(${esc(p.id)})">
                <td>${esc(p.id)}</td><td>${esc(p.member_code || '-')}</td><td>${esc(p.first_name)}</td>
                <td>${esc(p.last_name)}</td><td>${esc(p.gender || '-')}</td><td>${esc(p.age || '-')}</td>
                <td>${esc(p.enrolled_date || '-')}</td>
                <td>${FMT.format(p.total_minutes || 0)}</td><td>${FMT.format(p.total_records || 0)}</td></tr>`;
        });

        participantOffset += data.length;
        if (moreBtn) moreBtn.style.display = data.length >= PAGE_SIZE ? 'inline-block' : 'none';
    } catch (e) { console.error('participants error:', e); }
}

async function loadBulkRecords(append) {
    try {
        if (!append) bulkRecordOffset = 0;
        const bid = branchMode ? getBranchContext() : '';
        const url = bid
            ? `/api/records?record_type=bulk&branch_id=${bid}&limit=${PAGE_SIZE}&offset=${bulkRecordOffset}`
            : `/api/records?record_type=bulk&limit=${PAGE_SIZE}&offset=${bulkRecordOffset}`;
        const res = await fetch(url);
        const data = await res.json();
        const tbody = document.querySelector('#bulk-record-table tbody');
        const empty = document.getElementById('bulk-record-empty');
        const count = document.getElementById('bulk-record-count');
        const moreBtn = document.getElementById('bulk-record-more');

        if (!append) tbody.innerHTML = '';
        count.textContent = '';

        if (data.length === 0 && bulkRecordOffset === 0) { empty.style.display = 'block'; if (moreBtn) moreBtn.style.display = 'none'; return; }
        empty.style.display = 'none';

        data.forEach(r => {
            const ms = (r.morning_male||0)+(r.morning_female||0)+(r.morning_unspecified||0);
            const as = (r.afternoon_male||0)+(r.afternoon_female||0)+(r.afternoon_unspecified||0);
            const es = (r.evening_male||0)+(r.evening_female||0)+(r.evening_unspecified||0);
            tbody.innerHTML += `<tr>
                <td>${esc(r.id)}</td><td>${esc(r.name)}</td><td>${FMT.format(r.minutes)}</td>
                <td>${ms || '-'}</td><td>${as || '-'}</td><td>${es || '-'}</td>
                <td>${esc(r.date)}</td><td>${esc(r.status)}</td></tr>`;
        });

        bulkRecordOffset += data.length;
        if (moreBtn) moreBtn.style.display = data.length >= PAGE_SIZE ? 'inline-block' : 'none';
    } catch (e) { console.error('bulk records error:', e); }
}

async function loadIndRecords(append) {
    try {
        if (!append) indRecordOffset = 0;
        const bid = branchMode ? getBranchContext() : '';
        const url = bid
            ? `/api/records?record_type=individual&branch_id=${bid}&limit=${PAGE_SIZE}&offset=${indRecordOffset}`
            : `/api/records?record_type=individual&limit=${PAGE_SIZE}&offset=${indRecordOffset}`;
        const res = await fetch(url);
        const data = await res.json();
        const tbody = document.querySelector('#ind-record-table tbody');
        const empty = document.getElementById('ind-record-empty');
        const count = document.getElementById('ind-record-count');
        const moreBtn = document.getElementById('ind-record-more');

        if (!append) tbody.innerHTML = '';
        count.textContent = '';

        if (data.length === 0 && indRecordOffset === 0) { empty.style.display = 'block'; if (moreBtn) moreBtn.style.display = 'none'; return; }
        empty.style.display = 'none';

        data.forEach(r => {
            const ms = (r.morning_male||0)+(r.morning_female||0)+(r.morning_unspecified||0);
            const as = (r.afternoon_male||0)+(r.afternoon_female||0)+(r.afternoon_unspecified||0);
            const es = (r.evening_male||0)+(r.evening_female||0)+(r.evening_unspecified||0);
            tbody.innerHTML += `<tr>
                <td>${esc(r.id)}</td><td>${esc(r.member_code || '-')}</td><td>${esc(r.name)}</td><td>${FMT.format(r.minutes)}</td>
                <td>${ms ? '✓' : ''}</td><td>${as ? '✓' : ''}</td><td>${es ? '✓' : ''}</td>
                <td>${esc(r.date)}</td><td>${esc(r.status)}</td></tr>`;
        });

        indRecordOffset += data.length;
        if (moreBtn) moreBtn.style.display = data.length >= PAGE_SIZE ? 'inline-block' : 'none';
    } catch (e) { console.error('ind records error:', e); }
}

async function importBranches(input) {
    const file = input.files[0]; if (!file) return;
    const status = document.getElementById('import-branch-status');
    status.textContent = 'กำลังนำเข้า...'; status.style.color = '#666';
    try {
        const fd = new FormData(); fd.append('file', file);
        const res = await fetch('/api/branches/import', { method: 'POST', body: fd });
        const data = await res.json();
        if (res.ok) { status.textContent = data.message; status.style.color = '#43a047'; loadBranchTable(); }
        else { status.textContent = data.detail?.message || 'เกิดข้อผิดพลาด'; status.style.color = '#e53935'; }
    } catch (e) { status.textContent = 'เกิดข้อผิดพลาด'; status.style.color = '#e53935'; }
    input.value = '';
}

async function importOrgs(input) {
    const file = input.files[0]; if (!file) return;
    const status = document.getElementById('import-status');
    status.textContent = 'กำลังนำเข้า...'; status.style.color = '#666';
    try {
        const fd = new FormData(); fd.append('file', file);
        const res = await fetch('/api/organizations/import', { method: 'POST', body: fd });
        const data = await res.json();
        if (res.ok) { status.textContent = data.message; status.style.color = '#43a047'; loadOrganizations(); }
        else { status.textContent = data.detail?.message || 'เกิดข้อผิดพลาด'; status.style.color = '#e53935'; }
    } catch (e) { status.textContent = 'เกิดข้อผิดพลาด'; status.style.color = '#e53935'; }
    input.value = '';
}

async function importRecords(input, type) {
    const file = input.files[0]; if (!file) return;
    const statusId = type === 'bulk' ? 'import-bulk-status' : 'import-ind-status';
    const status = document.getElementById(statusId);
    status.textContent = 'กำลังนำเข้า...'; status.style.color = '#666';
    try {
        const fd = new FormData(); fd.append('file', file);
        const res = await fetch('/api/records/import', { method: 'POST', body: fd });
        const data = await res.json();
        if (res.ok) { status.textContent = data.message; status.style.color = '#43a047'; loadBulkRecords(); loadIndRecords(); }
        else { status.textContent = data.detail?.message || 'เกิดข้อผิดพลาด'; status.style.color = '#e53935'; }
    } catch (e) { status.textContent = 'เกิดข้อผิดพลาด'; status.style.color = '#e53935'; }
    input.value = '';
}

async function importParticipants(input) {
    const file = input.files[0]; if (!file) return;
    const status = document.getElementById('import-participant-status');
    status.textContent = 'กำลังนำเข้า...'; status.style.color = '#666';
    try {
        const fd = new FormData(); fd.append('file', file);
        const res = await fetch('/api/participants/import', { method: 'POST', body: fd });
        const data = await res.json();
        if (res.ok) { status.textContent = data.message; status.style.color = '#43a047'; loadParticipants(); }
        else { status.textContent = data.detail?.message || 'เกิดข้อผิดพลาด'; status.style.color = '#e53935'; }
    } catch (e) { status.textContent = 'เกิดข้อผิดพลาด'; status.style.color = '#e53935'; }
    input.value = '';
}

function updateLinks() {
    const bid = branchMode ? getBranchContext() : '';
    const el = (id) => document.getElementById(id);

    if (el('export-participant-link')) el('export-participant-link').href = bid ? `/api/participants/export?branch_id=${bid}` : '/api/participants/export';
    if (el('add-org-link')) el('add-org-link').href = bid ? `/register.html?branch=${bid}` : '/register.html';
    if (el('add-participant-link')) el('add-participant-link').href = bid ? `/register.html?branch=${bid}#individual` : '/register.html#individual';
    if (el('add-bulk-link')) el('add-bulk-link').href = bid ? `/record.html?branch=${bid}` : '/record.html';
    if (el('add-ind-link')) el('add-ind-link').href = bid ? `/record.html?branch=${bid}#ind` : '/record.html#ind';
    if (el('export-bulk-link')) el('export-bulk-link').href = bid ? `/api/records/export?record_type=bulk&branch_id=${bid}` : '/api/records/export?record_type=bulk';
    if (el('export-ind-link')) el('export-ind-link').href = bid ? `/api/records/export?record_type=individual&branch_id=${bid}` : '/api/records/export?record_type=individual';
}

function showSummaryMessage(sectionId, message) {
    const tbody = document.querySelector(`#${sectionId} tbody`);
    if (tbody) tbody.innerHTML = `<tr><td colspan="10" style="text-align:center; color:#999; padding:1rem;">${message}</td></tr>`;
}

// === Enrollments (central admin only) ===
async function loadEnrollments() {
    try {
        const res = await authFetch('/api/enrollments');
        if (!res.ok) return;
        const data = await res.json();
        const tbody = document.querySelector('#enrollment-table tbody');
        const empty = document.getElementById('enrollment-empty');
        const count = document.getElementById('enrollment-count');
        tbody.innerHTML = '';
        count.textContent = `(${data.length} สาขา, pending ${data.filter(e => e.status === 'pending').length})`;

        if (data.length === 0) { empty.style.display = 'block'; return; }
        empty.style.display = 'none';

        data.forEach(e => {
            const statusColor = e.status === 'approved' ? '#43a047' : e.status === 'rejected' ? '#e53935' : '#e65100';
            let actions = '';
            if (e.status === 'pending') {
                actions = `<button class="btn-approve" onclick="approveEnrollment(${e.id})">อนุมัติ</button> <button class="btn-reject" onclick="rejectEnrollment(${e.id})">ปฏิเสธ</button>`;
            } else {
                actions = `<span style="color:${statusColor}">${e.status}</span>`;
            }
            actions += ` <button style="font-size:0.75rem; padding:0.1rem 0.4rem; cursor:pointer;" onclick="editBranchNum(${e.id}, '${e.branch_number || ''}')">แก้เลข</button>`;
            tbody.innerHTML += `<tr>
                <td>${e.id}</td><td>${e.branch_number || '-'}</td><td>${e.branch_name}</td>
                <td>${e.admin1_name || '-'}<br><small>${e.admin1_email || ''}</small></td>
                <td>${e.admin2_name || '-'}<br><small>${e.admin2_email || ''}</small></td>
                <td>${e.admin3_name || '-'}<br><small>${e.admin3_email || ''}</small></td>
                <td style="color:${statusColor}">${e.status}</td>
                <td>${actions}</td></tr>`;
        });
    } catch (e) { console.error('enrollments error:', e); }
}

async function syncEnrollments() {
    const status = document.getElementById('sync-status');
    status.textContent = 'กำลังดึงข้อมูล...';
    status.style.color = '#666';
    try {
        const res = await authFetch('/api/enrollments/sync', { method: 'POST' });
        const data = await res.json();
        if (res.ok) {
            status.textContent = data.message;
            status.style.color = '#43a047';
            loadEnrollments();
        } else {
            status.textContent = data.detail?.message || 'เกิดข้อผิดพลาด';
            status.style.color = '#e53935';
        }
    } catch (e) {
        status.textContent = 'เกิดข้อผิดพลาด';
        status.style.color = '#e53935';
    }
}

async function syncOrgEnrollments() {
    const status = document.getElementById('sync-org-status');
    status.textContent = 'กำลังดึงข้อมูล...';
    status.style.color = '#666';
    try {
        const res = await authFetch('/api/ggs/sync-org-enrollments', { method: 'POST' });
        const data = await res.json();
        if (res.ok) {
            status.textContent = data.message;
            status.style.color = '#43a047';
            loadPendingOrgs();
        } else {
            status.textContent = data.detail?.message || 'เกิดข้อผิดพลาด';
            status.style.color = '#e53935';
        }
    } catch (e) {
        status.textContent = 'เกิดข้อผิดพลาด';
        status.style.color = '#e53935';
    }
}

async function approveEnrollment(id) {
    if (!confirm('อนุมัติสาขานี้? ระบบจะสร้าง user/password ให้ admin สาขา')) return;
    const res = await authFetch(`/api/enrollments/${id}/approve`, { method: 'PATCH' });
    const data = await res.json();
    if (res.ok) {
        let msg = data.message;
        if (data._credentials && data._credentials.length > 0) {
            msg += '\n\nUser/Password ที่สร้าง:\n';
            data._credentials.forEach(c => { msg += `${c.username} / ${c.password} (${c.name})\n`; });
        }
        alert(msg);
        loadEnrollments();
        loadUsers();
    } else {
        alert(data.detail?.message || 'เกิดข้อผิดพลาด');
    }
}

async function editBranchNum(id, current) {
    const num = prompt(`แก้เลขสาขา (ปัจจุบัน: ${current || 'ว่าง'}):`, current || '');
    if (num === null) return;
    const res = await authFetch(`/api/enrollments/${id}/update-branch`, {
        method: 'PATCH', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({branch_number: num}),
    });
    const data = await res.json();
    if (res.ok) { alert(data.message); loadEnrollments(); loadUsers(); }
    else alert(data.detail?.message || 'เกิดข้อผิดพลาด');
}

async function rejectEnrollment(id) {
    if (!confirm('ปฏิเสธสาขานี้?')) return;
    await authFetch(`/api/enrollments/${id}/reject`, { method: 'PATCH' });
    loadEnrollments();
}

// === Users (central admin only) ===
async function loadUsers() {
    try {
        const res = await authFetch('/api/users');
        if (!res.ok) return;
        const data = await res.json();
        const tbody = document.querySelector('#user-table tbody');
        const count = document.getElementById('user-count');
        tbody.innerHTML = '';
        count.textContent = `(${data.length} คน)`;

        data.forEach(u => {
            const editBtn = u.role === 'branch_admin'
                ? `<button style="font-size:0.75rem; padding:0.1rem 0.4rem; cursor:pointer;" onclick="editUser(${u.id}, '${u.username}', '${u.email || ''}')">แก้ไข</button>`
                : '';
            tbody.innerHTML += `<tr>
                <td>${u.id}</td><td>${u.username}</td><td>${u.full_name}</td>
                <td>${u.email || '-'}</td><td>${u.role}</td>
                <td>${u.branch_id || '-'}</td><td>${u.status}</td><td>${editBtn}</td></tr>`;
        });
    } catch (e) { console.error('users error:', e); }
}

// === GGS Sync (branch admin) ===
async function loadGgsUrls() {
    const bid = getBranchContext();
    if (!bid) return;
    try {
        const res = await fetch('/api/ggs/sources');
        const data = await res.json();
        const branch = data.find(b => b.branch_id === bid);
        if (branch) {
            // ggs_url_org เป็น central sheet — ใช้ค่า default ที่ fix ใน HTML ไม่ overwrite ต่อสาขา
            if (branch.ggs_url_participant) document.getElementById('ggs-url-participant').value = branch.ggs_url_participant;
            if (branch.ggs_url_record_bulk) document.getElementById('ggs-url-record-bulk').value = branch.ggs_url_record_bulk;
            if (branch.ggs_url_record_ind) document.getElementById('ggs-url-record-ind').value = branch.ggs_url_record_ind;
        }
    } catch (e) { console.error('load ggs urls error:', e); }
}

async function saveGgsUrls() {
    const bid = getBranchContext();
    const status = document.getElementById('ggs-sync-status');
    const res = await authFetch('/api/ggs/set-url', {
        method: 'PATCH', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
            branch_id: bid,
            ggs_url_org: document.getElementById('ggs-url-org').value.trim(),
            ggs_url_participant: document.getElementById('ggs-url-participant').value.trim(),
            ggs_url_record_bulk: document.getElementById('ggs-url-record-bulk').value.trim(),
            ggs_url_record_ind: document.getElementById('ggs-url-record-ind').value.trim(),
        }),
    });
    const data = await res.json();
    if (res.ok) { status.textContent = data.message; status.style.color = '#43a047'; }
    else { status.textContent = data.detail?.message || 'เกิดข้อผิดพลาด'; status.style.color = '#e53935'; }
}

async function syncBranchGgs() {
    const bid = getBranchContext();
    const status = document.getElementById('ggs-sync-status');
    status.textContent = 'กำลังดึงข้อมูล...'; status.style.color = '#666';
    try {
        const res = await authFetch('/api/ggs/sync-branch', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({branch_id: bid}),
        });
        const data = await res.json();
        if (res.ok) {
            let msg = 'สำเร็จ:';
            if (data.record_ind) msg += ` รายคน +${data.record_ind.created || 0}/${data.record_ind.updated || 0}`;
            if (data.record_bulk) msg += ` | กลุ่ม: ${data.record_bulk.message || 'skip'}`;
            if (data.org) msg += ` | org: ${data.org.message || 'skip'}`;
            if (data.participant) msg += ` | ผู้เข้าร่วม: ${data.participant.message || 'skip'}`;
            if (data.message) msg = data.message;
            status.textContent = msg; status.style.color = '#43a047';
            loadPendingOrgs(); loadPendingParticipants(); loadPending();
            loadOrganizations(); loadParticipants();
            loadBulkRecords(); loadIndRecords();
        } else {
            status.textContent = data.detail?.message || 'เกิดข้อผิดพลาด'; status.style.color = '#e53935';
        }
    } catch (e) { status.textContent = 'เกิดข้อผิดพลาด'; status.style.color = '#e53935'; }
}

async function editUser(id, currentUsername, currentEmail) {
    const newUsername = prompt(`แก้ username (ปัจจุบัน: ${currentUsername})\nแนะนำใช้ email:`, currentEmail || currentUsername);
    if (newUsername === null) return;
    const res = await authFetch(`/api/users/${id}`, {
        method: 'PATCH', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({username: newUsername}),
    });
    const data = await res.json();
    if (res.ok) { alert(data.message); loadUsers(); }
    else alert(data.detail?.message || 'เกิดข้อผิดพลาด');
}

// Detect branch mode
const contextBranch = getBranchContext();
branchMode = !!contextBranch;

async function initAdmin() {
    const res = await fetch('/api/branches');
    const branches = await res.json();
    const sel = document.getElementById('branch-select');
    branches.forEach(b => {
        const opt = document.createElement('option');
        opt.value = b.id;
        opt.textContent = `${b.id} — ${b.name}`;
        sel.appendChild(opt);
    });

    if (contextBranch && sel.querySelector(`option[value="${contextBranch}"]`)) {
        sel.value = contextBranch;
    }

    sel.addEventListener('change', () => {
        const bid = sel.value;
        setBranchContext(bid);
        if (bid) window.location.href = `/admin.html?branch=${bid}`;
        else window.location.href = '/admin.html';
    });

    if (branchMode) {
        // Admin สาขา — โหลดข้อมูลเฉพาะสาขา + pagination
        document.getElementById('admin-title').textContent = `Admin สาขา ${contextBranch}`;
        document.getElementById('section-branches').style.display = 'none';
        document.getElementById('org-section-title').textContent = `องค์กรในสาขา ${contextBranch}`;

        document.getElementById('section-ggs-sync').style.display = 'block';
        loadGgsUrls();
        loadPendingOrgs();
        loadPendingParticipants();
        loadPending();
        loadOrganizations();
        loadParticipants();
        loadBulkRecords();
        loadIndRecords();
    } else {
        // Admin กลาง — แสดงสรุป ไม่โหลดข้อมูลหนัก
        document.getElementById('admin-title').textContent = 'Admin กลาง';
        document.getElementById('section-enrollments').style.display = 'block';
        document.getElementById('section-users').style.display = 'block';
        loadEnrollments();
        loadUsers();
        loadPendingOrgs();
        loadPendingParticipants();
        loadBranchTable();
        loadOrganizations();

        // ไม่โหลด participants/records ทั้งหมด — แสดงข้อความแทน
        showSummaryMessage('participant-table', 'เลือกสาขาด้านบนเพื่อดูรายชื่อ');
        showSummaryMessage('bulk-record-table', 'เลือกสาขาด้านบนเพื่อดูบันทึก');
        showSummaryMessage('ind-record-table', 'เลือกสาขาด้านบนเพื่อดูบันทึก');
    }

    // Show username
    const user = getCurrentUser();
    const ud = document.getElementById('user-display');
    if (ud && user.full_name) ud.textContent = `${user.full_name} (${user.role})`;

    updateLinks();
}

initAdmin();
