// HTML escape (กัน XSS — feed message มีชื่อผู้ใช้ที่อาจฝัง script)
function _escFeed(v) {
    if (v === null || v === undefined) return '';
    return String(v)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

async function loadFeed() {
    try {
        const res = await fetch('/api/feed?limit=20');
        const data = await res.json();
        const list = document.getElementById('feed-list');
        list.innerHTML = '';

        data.forEach(item => {
            const time = item.timestamp ? new Date(item.timestamp).toLocaleString('th-TH') : '';
            list.innerHTML += `
                <div class="feed-item">
                    <div>${_escFeed(item.message)}</div>
                    <div class="feed-time">${_escFeed(time)}</div>
                </div>`;
        });
    } catch (e) {
        console.error('feed error:', e);
    }
}

loadFeed();
// Fallback polling every 60s (SSE handles real-time)
setInterval(loadFeed, 60000);
