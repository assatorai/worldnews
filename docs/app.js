/* G20 속보 웹앱: GitHub에서 30분마다 만들어 두는 data/g20.json 을 읽어 나라별 탭으로 보여준다.
 * (수집·같은 사건 묶기·나라별 30개 고르기·헤드라인 번역은 서버 쪽 collector/collect.py 가 처리) */
'use strict';

const DATA_URL = 'data/g20.json';
const PER_COUNTRY = 30;
const TAB_KEY = 'g20_tab';
let current = null;        // 마지막으로 받은 데이터
let fetchedAt = 0;
let tab = (() => { try { return localStorage.getItem(TAB_KEY) || 'kr'; } catch (e) { return 'kr'; } })();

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
  const token = ++loadToken;
  if (current) render(current);
  if (current && !force && Date.now() - fetchedAt < 60e3) return;
  try {
    const r = await fetch(`${DATA_URL}?t=${Math.floor(Date.now() / 60e3)}`, {cache: 'no-cache'});
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const data = await r.json();
    current = data; fetchedAt = Date.now();
    if (token === loadToken) render(data);
  } catch (e) {
    if (token === loadToken && !current) $('#list').innerHTML = `<div class="empty">불러오기 실패 (${esc(e.message)})<br>인터넷 연결을 확인하고 화면을 다시 열어 주세요.</div>`;
  }
}

function renderTabs(C, byC) {
  const codes = Object.keys(C);
  if (!codes.includes(tab)) tab = codes[0];
  const html = codes.map(c => `<button class="chip${c === tab ? ' on' : ''}" role="tab" aria-selected="${c === tab}" data-c="${esc(c)}">` +
    `${C[c].flag} ${esc(C[c].name)}<span class="n">${(byC[c] || []).length}</span></button>`).join('');
  const nav = $('#tabs');
  if (nav.innerHTML !== html) {
    const x = nav.scrollLeft;
    nav.innerHTML = html;
    nav.scrollLeft = x;
  }
}

function render(d) {
  const st = d.stories || [], C = d.countries || {};
  const byC = {};
  for (const s of st) (byC[s.c[0]] = byC[s.c[0]] || []).push(s);
  renderTabs(C, byC);
  const list = (byC[tab] || []).slice(0, PER_COUNTRY);
  const upd = Date.parse(d.updated) / 1000;
  const name = C[tab] ? `${C[tab].flag} ${C[tab].name}` : tab;
  $('#meta').textContent = `${name} 속보·주요 뉴스 ${list.length}개 · 매체 ${d.ok}/${d.total} · ${ago(upd)} 업데이트 (30분마다)` +
    (d.translation_paused ? ' · 일부 번역 대기 중' : '');
  if (!list.length) { $('#list').innerHTML = '<div class="empty">이 나라의 최근 24시간 뉴스가 없습니다.</div>'; return; }
  $('#list').innerHTML = list.map(s => {
    const others = s.c.slice(1).filter(c => C[c]).map(c => C[c].flag).join(' ');
    return `<article class="story">
      <div class="when">${s.b ? '<span class="badge">속보</span>' : ''}${s.n >= 3 ? '<span class="rg">주요</span>' : ''}
        <time>${fmt(s.time)} · ${ago(s.time)}</time>
        ${s.cats.map(x => `<span class="cat">${esc(x)}</span>`).join('')}${others ? ` <span>${others}</span>` : ''}</div>
      <a class="title" href="${esc(safeUrl(s.l))}" target="_blank" rel="noopener">${esc(s.k || s.t)}</a>
      <div class="src">${esc(s.s)}${s.n > 1 ? ` 외 ${s.n - 1}개 매체 보도` : ''}</div>
    </article>`;
  }).join('') + `<div class="more">속보 표시·여러 매체 보도·국회/국방 발표를 먼저, 모자라면 최신 기사로 채워 나라별 최대 ${PER_COUNTRY}개 (최신순)<br>
    기사를 한국어로 보려면 크롬 기사 화면에서 ⋮ → 번역 → '항상 번역'을 한 번 켜 두세요</div>`;
}

function selectTab(c, dir) {
  if (!c || c === tab) return;
  tab = c;
  try { localStorage.setItem(TAB_KEY, tab); } catch (err) { /* 무시 */ }
  if (current) render(current);
  const b = $(`#tabs button[data-c="${CSS.escape(c)}"]`);
  if (b) b.scrollIntoView({inline: 'center', block: 'nearest', behavior: 'smooth'});
  window.scrollTo(0, 0);
  if (dir) {   // 스와이프 방향으로 살짝 밀려 들어오는 효과
    const list = $('#list');
    list.classList.remove('slide-l', 'slide-r');
    void list.offsetWidth;
    list.classList.add(dir > 0 ? 'slide-l' : 'slide-r');
  }
}

$('#tabs').addEventListener('click', e => {
  const b = e.target.closest('button[data-c]');
  if (b) selectTab(b.dataset.c);
});

// 좌우 스와이프로 이웃 나라 탭으로 이동 (왼쪽으로 밀면 다음 나라, 오른쪽으로 밀면 이전 나라)
let sx = 0, sy = 0, st0 = 0, swiping = false;
const main = $('#list');
main.addEventListener('touchstart', e => {
  if (e.touches.length !== 1) { swiping = false; return; }
  sx = e.touches[0].clientX; sy = e.touches[0].clientY; st0 = Date.now(); swiping = true;
}, {passive: true});
main.addEventListener('touchend', e => {
  if (!swiping || !current) return;
  swiping = false;
  const t = e.changedTouches[0];
  const dx = t.clientX - sx, dy = t.clientY - sy;
  if (Math.abs(dx) < 60 || Math.abs(dx) < Math.abs(dy) * 1.5 || Date.now() - st0 > 800) return;
  const codes = Object.keys(current.countries || {});
  const i = codes.indexOf(tab);
  const next = codes[i + (dx < 0 ? 1 : -1)];
  selectTab(next, dx < 0 ? 1 : -1);
}, {passive: true});
main.addEventListener('touchcancel', () => { swiping = false; }, {passive: true});
// 검색: Google 검색 결과를 크롬 새 탭으로 연다 (빈 검색어는 무시)
$('#search').addEventListener('submit', e => {
  const q = $('#q').value.trim();
  if (!q) { e.preventDefault(); $('#q').focus(); return; }
  $('#q').value = q;
  setTimeout(() => { $('#q').blur(); }, 0);
});

// 서버는 30분마다 새로 만들므로 화면은 5분마다 확인
setInterval(() => { if (!document.hidden) load(true); }, 5 * 60e3);
document.addEventListener('visibilitychange', () => { if (!document.hidden) load(false); });
load(false);

// 홈 화면 앱(PWA): 오프라인일 때도 마지막으로 본 화면을 보여주기 위한 서비스 워커
if ('serviceWorker' in navigator) navigator.serviceWorker.register('sw.js').catch(() => {});
