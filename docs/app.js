/* 세계 속보 웹앱: GitHub에서 15분마다 만들어 두는 data/<지역>.json 을 읽어 보여준다.
 * (수집·같은 사건 묶기·한국어 번역은 서버 쪽 collector/collect.py 가 처리) */
'use strict';

const REGIONS = {us: '미국', jp: '일본', eu: '유럽', cn: '중국', me: '중동'};
const S = {region: 'us', cats: new Set(), breaking: false};
const cache = {};          // region -> {data, at}
const openKeys = new Set(); // 펼쳐 둔 '같은 소식' 목록 (새로고침해도 유지)
try { const r = localStorage.getItem('region'); if (r && REGIONS[r]) S.region = r; } catch (e) { /* 무시 */ }

const $ = s => document.querySelector(s);
const esc = s => String(s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const safeUrl = u => /^https?:\/\//i.test(u || '') ? u : '#';
const fmt = t => new Date(t * 1000).toLocaleString('ko-KR', {month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false});
function ago(t) {
  const m = Math.round((Date.now() / 1000 - t) / 60);
  if (m < 1) return '방금'; if (m < 60) return m + '분 전';
  const h = Math.floor(m / 60); return h < 24 ? h + '시간 전' : Math.floor(h / 24) + '일 전';
}

let loadToken = 0;
async function load(force) {
  const region = S.region, token = ++loadToken, c = cache[region];
  if (c) render(c.data);
  else $('#list').innerHTML = `<div class="empty"><span class="spin">↻</span><br>${REGIONS[region]} 소식 불러오는 중…</div>`;
  if (c && !force && Date.now() - c.at < 60e3) return;
  $('#refresh').classList.add('busy');
  try {
    const r = await fetch(`data/${region}.json?t=${Math.floor(Date.now() / 60e3)}`, {cache: 'no-cache'});
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const data = await r.json();
    cache[region] = {data, at: Date.now()};
    if (token === loadToken) render(data);
  } catch (e) {
    if (token === loadToken && !c) $('#list').innerHTML = `<div class="empty">불러오기 실패 (${esc(e.message)})<br>인터넷 연결을 확인하고 ↻ 를 눌러 주세요.</div>`;
  } finally { if (token === loadToken) $('#refresh').classList.remove('busy'); }
}

function render(d) {
  let st = d.stories;
  if (S.cats.size) st = st.filter(s => s.cats.some(c => S.cats.has(c)));
  if (S.breaking) st = st.filter(s => s.b || s.n >= 3);
  const upd = Date.parse(d.updated) / 1000;
  $('#meta').textContent = `${REGIONS[S.region]} · 매체 ${d.ok}/${d.total} · 기사 ${d.articles}건 → 사건 ${st.length}개 · 최근 24시간 · ${ago(upd)} 업데이트` +
    (d.translation_paused ? ' · 일부 번역 대기 중' : '');
  if (!st.length) { $('#list').innerHTML = '<div class="empty">해당 조건의 기사가 없습니다.</div>'; return; }
  $('#list').innerHTML = st.map(s => {
    const lead = s.src[0], names = [...new Set(s.src.map(x => x.s))], key = lead.l || lead.t;
    return `<article class="story">
      <div class="when">${s.b ? '<span class="badge">속보</span>' : ''}
        <time>${fmt(s.time)} · ${ago(s.time)}</time>
        ${s.cats.map(x => `<span class="cat">${esc(x)}</span>`).join('')}
        <span class="src-name">${esc(names[0])}</span></div>
      <a class="title" href="${esc(safeUrl(lead.l))}" target="_blank" rel="noopener">${esc(lead.k)}</a>
      <div class="orig">${esc(lead.t)}</div>
      ${s.src.length > 1 ? `<details data-k="${esc(key)}"${openKeys.has(key) ? ' open' : ''}><summary>▸ 같은 소식 ${s.n}개 매체 (${esc(names.slice(1, 4).join(', '))}${names.length > 4 ? ' 외' : ''})</summary>
        ${s.src.map(x => `<div class="src"><b>${esc(x.s)}</b><a href="${esc(safeUrl(x.l))}" target="_blank" rel="noopener">${esc(x.k)}</a><div class="orig">${esc(x.t)}</div><time>${fmt(x.time)}</time></div>`).join('')}
      </details>` : ''}
    </article>`;
  }).join('');
}

document.addEventListener('toggle', e => {
  const k = e.target.dataset && e.target.dataset.k; if (!k) return;
  e.target.open ? openKeys.add(k) : openKeys.delete(k);
}, true);
$('#regions').onclick = e => {
  const b = e.target.closest('[data-r]'); if (!b || b.dataset.r === S.region) return;
  S.region = b.dataset.r;
  try { localStorage.setItem('region', S.region); } catch (x) { /* 무시 */ }
  document.querySelectorAll('#regions .chip').forEach(x => x.classList.toggle('on', x === b));
  window.scrollTo(0, 0);
  load(false);
};
$('#filters').onclick = e => {
  const b = e.target.closest('button'); if (!b) return;
  if (b.id === 'orig') { document.body.classList.toggle('show-orig'); b.classList.toggle('on'); return; }
  if (b.id === 'breaking') { S.breaking = !S.breaking; b.classList.toggle('on', S.breaking); }
  else { const c = b.dataset.c; S.cats.has(c) ? S.cats.delete(c) : S.cats.add(c); b.classList.toggle('on', S.cats.has(c)); }
  if (cache[S.region]) render(cache[S.region].data);
};
$('#refresh').onclick = () => load(true);
document.querySelectorAll('#regions .chip').forEach(x => x.classList.toggle('on', x.dataset.r === S.region));
setInterval(() => { if (!document.hidden) load(true); }, 3 * 60e3);
document.addEventListener('visibilitychange', () => { if (!document.hidden) load(false); });
load(false);

// 홈 화면 앱(PWA): 오프라인일 때도 마지막으로 본 화면을 보여주기 위한 서비스 워커
if ('serviceWorker' in navigator) navigator.serviceWorker.register('sw.js').catch(() => {});
