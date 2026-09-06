const FMT = new Intl.NumberFormat('th-TH');

// HTML escape helper (กัน stored XSS จากชื่อ/ข้อมูลผู้ใช้)
function esc(v) {
    if (v === null || v === undefined) return '';
    return String(v)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

function formatThaiDate(str) {
    if (!str) return '-';
    const d = new Date(str);
    const day = d.getDate();
    const months = ['มกราคม','กุมภาพันธ์','มีนาคม','เมษายน','พฤษภาคม','มิถุนายน',
                    'กรกฎาคม','สิงหาคม','กันยายน','ตุลาคม','พฤศจิกายน','ธันวาคม'];
    const month = months[d.getMonth()];
    const year = d.getFullYear() + 543;
    return `${day} ${month} พ.ศ. ${year}`;
}

function updateLastUpdated() {
    const el = document.getElementById('last-updated');
    if (el) {
        const now = new Date();
        el.textContent = 'อัพเดทล่าสุด: ' + now.toLocaleTimeString('th-TH');
    }
}

async function loadStats() {
    try {
        const res = await fetch('/api/stats/total');
        const data = await res.json();
        animateCounter(data.total_minutes);
        updateProgress(data.total_minutes);
        updateLastUpdated();
    } catch (e) {
        console.error('stats error:', e);
    }
}

function animateCounter(target) {
    const el = document.getElementById('grand-counter');
    const start = parseInt(el.textContent.replace(/,/g, '')) || 0;
    const diff = target - start;
    const steps = 60;
    let step = 0;

    function tick() {
        step++;
        const val = Math.floor(start + (diff * step / steps));
        el.textContent = FMT.format(val);
        if (step < steps) requestAnimationFrame(tick);
        else el.textContent = FMT.format(target);
    }
    tick();
}

function updateProgress(current) {
    const target = 49000000;
    const pct = Math.min((current / target) * 100, 100);
    document.getElementById('progress-fill').style.width = pct + '%';
    document.getElementById('progress-text').textContent = pct.toFixed(2) + '%';
}

async function loadProjection() {
    try {
        const res = await fetch('/api/projection');
        const d = await res.json();

        document.getElementById('date-start').textContent = formatThaiDate(d.start_date);
        document.getElementById('date-today').textContent = formatThaiDate(d.today);
        document.getElementById('date-end').textContent = formatThaiDate(d.deadline);

        const projDateEl = document.getElementById('proj-date');
        if (d.current_minutes >= d.target_minutes) {
            projDateEl.textContent = 'ครบเป้าแล้ว!';
        } else if (d.estimated_completion_date) {
            const estYear = new Date(d.estimated_completion_date).getFullYear();
            const deadlineYear = new Date(d.deadline).getFullYear();
            if (estYear <= deadlineYear + 1) {
                projDateEl.textContent = formatThaiDate(d.estimated_completion_date);
            } else {
                projDateEl.textContent = 'เกินกำหนด — ต้องเร่ง!';
            }
        } else {
            projDateEl.textContent = 'ยังประเมินไม่ได้';
        }

        document.getElementById('proj-needed').textContent = FMT.format(d.daily_rate_needed);
        document.getElementById('proj-current').textContent = FMT.format(d.daily_rate_current);
        document.getElementById('proj-days').textContent = d.days_remaining;

        const statusEl = document.getElementById('proj-status');
        if (d.current_minutes >= d.target_minutes) {
            statusEl.textContent = 'ครบเป้าแล้ว!';
            statusEl.className = 'proj-status on-track';
        } else if (d.on_track) {
            statusEl.textContent = 'ทันกำหนด!';
            statusEl.className = 'proj-status on-track';
        } else {
            statusEl.textContent = 'ต้องเร่งเพิ่ม';
            statusEl.className = 'proj-status off-track';
        }
    } catch (e) {
        console.error('projection error:', e);
    }
}

// Track current leaderboard view
let currentLeaderboardType = 'branch';

async function loadLeaderboard(type, btn) {
    currentLeaderboardType = type;

    if (btn) {
        btn.parentElement.querySelectorAll('button').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
    }

    try {
        const res = await fetch(`/api/leaderboard?type=${type}&limit=10`);
        const data = await res.json();
        const tbody = document.querySelector('#leaderboard-table tbody');
        tbody.innerHTML = '';

        data.forEach(item => {
            const name = type === 'branch' ? item.branch_name : item.name;
            const extra = type === 'org' && item.org_type ? ` <small>(${esc(item.org_type)})</small>` : '';
            tbody.innerHTML += `<tr><td>${esc(item.rank)}</td><td>${esc(name)}${extra}</td><td>${FMT.format(item.minutes)}</td></tr>`;
        });
    } catch (e) {
        console.error('leaderboard error:', e);
    }
}

// Track current table view
let currentTableView = 'province';

async function loadProvinceTable(view, btn) {
    currentTableView = view;

    if (btn) {
        btn.parentElement.querySelectorAll('button').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
    }

    const thead = document.getElementById('province-table-head');
    const tbody = document.getElementById('province-table-body');
    tbody.innerHTML = '';

    try {
        if (view === 'province') {
            thead.innerHTML = '<tr><th>#</th><th>จังหวัด</th><th>นาที</th><th>รายการ</th></tr>';
            const res = await fetch('/api/stats/by-province');
            const data = await res.json();
            data.forEach((d, i) => {
                tbody.innerHTML += `<tr><td>${i + 1}</td><td>${esc(d.province)}</td><td>${FMT.format(d.minutes)}</td><td>${FMT.format(d.records)}</td></tr>`;
            });
        } else if (view === 'group') {
            thead.innerHTML = '<tr><th>#</th><th>กลุ่ม</th><th>จังหวัด</th><th>สาขา</th><th>นาที</th></tr>';
            const res = await fetch('/api/stats/by-group');
            const data = await res.json();
            data.forEach((d, i) => {
                tbody.innerHTML += `<tr><td>${i + 1}</td><td>${esc(d.group_name)}</td><td>${esc(d.provinces.join(', '))}</td><td>${esc(d.branches_count)}</td><td>${FMT.format(d.minutes)}</td></tr>`;
            });
        } else if (view === 'branch') {
            thead.innerHTML = '<tr><th>#</th><th>สาขา</th><th>จังหวัด</th><th>นาที</th></tr>';
            const res = await fetch('/api/stats/by-branch');
            const data = await res.json();
            data.forEach((d, i) => {
                tbody.innerHTML += `<tr><td>${i + 1}</td><td>${esc(d.branch_name)}</td><td>${esc(d.province)}</td><td>${FMT.format(d.minutes)}</td></tr>`;
            });
        } else if (view === 'org') {
            thead.innerHTML = '<tr><th>#</th><th>องค์กร</th><th>ประเภท</th><th>จังหวัด</th><th>นาที</th><th>รายการ</th></tr>';
            const res = await fetch('/api/organizations');
            const all = await res.json();
            // Show only "หน่วยงาน" external orgs (exclude PLJ สถาบันพลังจิตตานุภาพ)
            const data = all.filter(d => d.org_type === 'หน่วยงาน');
            data.sort((a, b) => b.total_minutes - a.total_minutes);
            data.forEach((d, i) => {
                tbody.innerHTML += `<tr><td>${i + 1}</td><td>${esc(d.name)}</td><td>${esc(d.org_type || '-')}</td><td>${esc(d.province || '-')}</td><td>${FMT.format(d.total_minutes)}</td><td>${FMT.format(d.total_records)}</td></tr>`;
            });
        }
    } catch (e) {
        console.error('province table error:', e);
    }
}

// Refresh all dashboard sections
function refreshAll() {
    loadStats();
    loadProjection();
    loadLeaderboard(currentLeaderboardType);
    loadProvinceTable(currentTableView);
    // Map refresh — reload province data + markers if active
    if (typeof loadProvinceData === 'function') loadProvinceData();
    if (typeof currentView !== 'undefined' && currentView === 'markers' && typeof loadMarkers === 'function') {
        loadMarkers();
    }
}

// --- SSE: Real-time updates ---
function connectSSE() {
    const evtSource = new EventSource('/api/sse');

    evtSource.addEventListener('approved', () => {
        // Record approved — refresh stats, leaderboard, table, map
        refreshAll();
    });

    evtSource.addEventListener('record', () => {
        // New record submitted — refresh feed
        if (typeof loadFeed === 'function') loadFeed();
    });

    evtSource.addEventListener('rejected', () => {
        if (typeof loadFeed === 'function') loadFeed();
    });

    evtSource.onerror = () => {
        // Connection lost — will auto-reconnect (EventSource default behavior)
        console.warn('SSE connection lost, will reconnect...');
    };

    return evtSource;
}

// Init
loadStats();
loadProjection();
loadLeaderboard('branch');
loadProvinceTable('province');

// Connect SSE for real-time updates
connectSSE();

// Fallback polling every 60s (in case SSE disconnects)
setInterval(refreshAll, 60000);
