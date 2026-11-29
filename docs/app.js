/* 세계 속보 웹앱: GitHub에서 15분마다 만들어 두는 data/<지역>.json 을 읽어 보여준다.
 * (수집·같은 사건 묶기·한국어 번역은 서버 쪽 collector/collect.py 가 처리) */
'use strict';

const REGIONS = {kr: '한국', us: '미국', jp: '일본', eu: '유럽', cn: '중국', me: '중동', ai: 'AI 기업'};
const S = {region: 'kr', cats: new Set(), breaking: false};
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

const FLAGS = {kr: '🇰🇷', us: '🇺🇸', jp: '🇯🇵', eu: '🇪🇺', cn: '🇨🇳', me: '🌙', ai: '🤖'};
// AI 기업 탭에서만 '기업 발표' 분야 버튼을 보여줌
function markAiView() {
  const on = !S.breaking && S.region === 'ai';
  document.body.classList.toggle('ai-view', on);
  if (!on && S.cats.delete('기업 발표')) document.querySelector('[data-c="기업 발표"]').classList.remove('on');
}
// 지금 보는 화면의 데이터 이름: 속보만이면 전 지역 속보(breaking), 아니면 지역
const viewKey = () => S.breaking ? 'breaking' : S.region;

let loadToken = 0;
async function load(force) {
  const key = viewKey(), token = ++loadToken, c = cache[key];
  if (c) render(c.data);
  else $('#list').innerHTML = `<div class="empty"><span class="spin">↻</span><br>${S.breaking ? '전 지역 속보' : REGIONS[key] + ' 소식'} 불러오는 중…</div>`;
  if (c && !force && Date.now() - c.at < 60e3) return;
  $('#refresh').classList.add('busy');
  try {
    const r = await fetch(`data/${key}.json?t=${Math.floor(Date.now() / 60e3)}`, {cache: 'no-cache'});
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const data = await r.json();
    cache[key] = {data, at: Date.now()};
    if (token === loadToken) render(data);
  } catch (e) {
    if (token === loadToken && !c) $('#list').innerHTML = `<div class="empty">불러오기 실패 (${esc(e.message)})<br>인터넷 연결을 확인하고 ↻ 를 눌러 주세요.</div>`;
  } finally { if (token === loadToken) $('#refresh').classList.remove('busy'); }
}

function render(d) {
  let st = d.stories;
  if (S.cats.size) st = st.filter(s => s.cats.some(c => S.cats.has(c)));
  const upd = Date.parse(d.updated) / 1000;
  st = st.slice(0, MAX_SHOW);   // 최신순 최대 30개만
  const where = S.breaking ? '🔴 전 지역 속보' : REGIONS[S.region];
  $('#meta').textContent = `${where} · 매체 ${d.ok}/${d.total} · 최신 ${st.length}개 사건 · ${ago(upd)} 업데이트` +
    (d.translation_paused ? ' · 일부 번역 대기 중' : '');
  document.body.classList.toggle('all-regions', S.breaking);
  markAiView();
  if (!st.length) { $('#list').innerHTML = '<div class="empty">해당 조건의 기사가 없습니다.</div>'; return; }
  let footer;
  if (S.breaking) footer = '한국·미국·일본·유럽·중국·중동의 속보(속보 표시 또는 3개 이상 매체 보도)를 모아 최신순으로<br>지역별로 보려면 🔴 속보만을 끄거나 지역 버튼을 누르세요';
  else {
    const i = REG_ORDER.indexOf(S.region), prev = REG_ORDER[i - 1], next = REG_ORDER[i + 1];
    footer = `${prev ? '← ' + REGIONS[prev] : ''}${prev && next ? ' · ' : ''}${next ? REGIONS[next] + ' →' : ''}<br>좌우로 밀어서 다른 지역 보기`;
  }
  $('#list').innerHTML = cardsHtml(st) + `<div class="more">${footer}</div>`;
}

const MAX_SHOW = 30;
const REG_ORDER = Object.keys(REGIONS);

function cardsHtml(list) {
  return list.map(s => {
    const lead = s.src[0], names = [...new Set(s.src.map(x => x.s))], key = lead.l || lead.t;
    return `<article class="story">
      <div class="when">${s.rg ? `<span class="rg">${s.rg.map(r => FLAGS[r] + ' ' + REGIONS[r]).join(' · ')}</span>` : ''}${s.b ? '<span class="badge">속보</span>' : ''}
        <time>${fmt(s.time)} · ${ago(s.time)}</time>
        ${s.cats.map(x => `<span class="cat">${esc(x)}</span>`).join('')}
        <span class="src-name">${esc(names[0])}</span></div>
      <a class="title" href="${esc(safeUrl(lead.l))}" target="_blank" rel="noopener">${esc(s.k || lead.k || lead.t)}</a>
      <div class="orig">${esc(lead.t)}</div>
      ${s.src.length > 1 ? `<details data-k="${esc(key)}"${openKeys.has(key) ? ' open' : ''}><summary>▸ 같은 소식 ${s.n}개 매체 (${esc(names.slice(1, 4).join(', '))}${names.length > 4 ? ' 외' : ''})</summary>
        <div class="hint">매체별 제목은 원문 그대로 · 기사에서 브라우저 번역(⋮ → 번역)을 쓰세요</div>
        ${s.src.map(x => `<div class="src"><b>${esc(x.s)}</b><a href="${esc(safeUrl(x.l))}" target="_blank" rel="noopener">${esc(x.t)}</a><time>${fmt(x.time)}</time></div>`).join('')}
      </details>` : ''}
    </article>`;
  }).join('');
}

document.addEventListener('toggle', e => {
  const k = e.target.dataset && e.target.dataset.k; if (!k) return;
  e.target.open ? openKeys.add(k) : openKeys.delete(k);
}, true);
// 지역 바꾸기 (dir: 1=다음 지역으로 왼쪽 밀기, -1=이전 지역, 0=버튼으로 선택)
function switchRegion(r, dir) {
  if (!REGIONS[r] || r === S.region) return;
  S.region = r;
  markAiView();
  try { localStorage.setItem('region', S.region); } catch (x) { /* 무시 */ }
  document.querySelectorAll('#regions .chip').forEach(x => {
    x.classList.toggle('on', x.dataset.r === r);
    if (x.dataset.r === r) x.scrollIntoView({inline: 'center', block: 'nearest', behavior: 'smooth'});
  });
  window.scrollTo(0, 0);
  const list = $('#list');
  if (!dir) { resetSwipe(); load(false); return; }
  // 밀어낸 방향으로 사라졌다가 반대쪽에서 들어오는 효과
  list.style.transition = 'transform .15s ease-in, opacity .15s';
  list.style.transform = `translateX(${-dir * 35}%)`;
  list.style.opacity = '0';
  setTimeout(() => {
    load(false);
    list.style.transition = 'none';
    list.style.transform = `translateX(${dir * 35}%)`;
    void list.offsetWidth;   // 위치를 먼저 확정한 뒤 제자리로 미끄러져 들어오게
    list.style.transition = 'transform .2s ease-out, opacity .2s';
    resetSwipe();
  }, 150);
}
function resetSwipe() { const l = $('#list'); l.style.transform = ''; l.style.opacity = ''; }

$('#regions').onclick = e => {
  const b = e.target.closest('[data-r]'); if (!b) return;
  if (S.breaking) {             // 전 지역 속보를 보다가 지역을 누르면 → 그 지역 화면으로
    setBreaking(false);
    if (b.dataset.r === S.region) { load(false); return; }
  }
  switchRegion(b.dataset.r, 0);
};

function setBreaking(on) {
  S.breaking = on;
  $('#breaking').classList.toggle('on', on);
  document.body.classList.toggle('all-regions', on);
  markAiView();
  window.scrollTo(0, 0);
}

// ───────── 좌우로 밀어서 지역 이동 (목록 부분) ─────────
(() => {
  const list = $('#list');
  let sx = 0, sy = 0, dx = 0, axis = null, active = false;
  list.addEventListener('touchstart', e => {
    if (e.touches.length !== 1 || S.breaking) { active = false; return; }   // 전 지역 속보에서는 밀기 없음
    active = true; axis = null; dx = 0;
    sx = e.touches[0].clientX; sy = e.touches[0].clientY;
    list.style.transition = 'none';
  }, {passive: true});
  list.addEventListener('touchmove', e => {
    if (!active) return;
    const mx = e.touches[0].clientX - sx, my = e.touches[0].clientY - sy;
    if (!axis && (Math.abs(mx) > 12 || Math.abs(my) > 12)) axis = Math.abs(mx) > Math.abs(my) * 1.4 ? 'x' : 'y';
    if (axis !== 'x') return;
    const i = REG_ORDER.indexOf(S.region);
    const edge = (mx > 0 && i === 0) || (mx < 0 && i === REG_ORDER.length - 1);
    dx = mx;
    list.style.transform = `translateX(${edge ? mx * 0.15 : mx * 0.6}px)`;   // 끝 지역에서는 살짝만 움직임
    list.style.opacity = String(1 - Math.min(Math.abs(mx) / 700, 0.35));
  }, {passive: true});
  const end = () => {
    if (!active) return;
    active = false;
    list.style.transition = 'transform .2s ease-out, opacity .2s';
    if (axis === 'x' && Math.abs(dx) > 70) {
      const i = REG_ORDER.indexOf(S.region), ni = dx < 0 ? i + 1 : i - 1;
      if (ni >= 0 && ni < REG_ORDER.length) { switchRegion(REG_ORDER[ni], dx < 0 ? 1 : -1); return; }
    }
    resetSwipe();
  };
  list.addEventListener('touchend', end);
  list.addEventListener('touchcancel', end);
})();
$('#filters').onclick = e => {
  const b = e.target.closest('button'); if (!b) return;
  if (b.id === 'orig') { document.body.classList.toggle('show-orig'); b.classList.toggle('on'); return; }
  if (b.id === 'breaking') { setBreaking(!S.breaking); load(false); return; }   // 전 지역 속보 ↔ 지역별
  const c = b.dataset.c; S.cats.has(c) ? S.cats.delete(c) : S.cats.add(c); b.classList.toggle('on', S.cats.has(c));
  if (cache[viewKey()]) render(cache[viewKey()].data);
};
$('#refresh').onclick = () => load(true);

// ───────── ⚡ 지금 수집: GitHub에 즉시 실행(workflow_dispatch) 요청 ─────────
// 주소(아이디.github.io/저장소/)에서 저장소를 알아낸다
const OWNER = location.hostname.endsWith('.github.io') ? location.hostname.split('.')[0] : 'assatorai';
const REPO = location.hostname.endsWith('.github.io') ? (location.pathname.split('/')[1] || 'worldnews') : 'worldnews';
const TOKEN_KEY = 'gh_dispatch_token';
const getToken = () => { try { return localStorage.getItem(TOKEN_KEY) || ''; } catch (e) { return ''; } };
const setToken = t => { try { t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY); } catch (e) { /* 무시 */ } };
let collecting = false;
$('#repoName').textContent = `${OWNER}/${REPO}`;

function note(msg) { $('#meta').textContent = msg; }

async function collectNow() {
  if (collecting) { note('⚡ 이미 수집 중입니다… 끝나면 자동으로 바뀝니다'); return; }
  const token = getToken();
  if (!token) { $('#tokenInput').value = ''; $('#setup').showModal(); return; }
  collecting = true;
  const btn = $('#collect');
  btn.classList.add('running'); btn.textContent = '⚡ 수집 중…';
  const key = viewKey();
  const before = cache[key] ? cache[key].data.updated : '';
  try {
    const r = await fetch(`https://api.github.com/repos/${OWNER}/${REPO}/actions/workflows/update.yml/dispatches`, {
      method: 'POST',
      headers: {'Authorization': 'Bearer ' + token, 'Accept': 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28', 'Content-Type': 'application/json'},
      body: JSON.stringify({ref: 'main'}),
    });
    if (r.status === 401 || r.status === 403 || r.status === 404) {
      setToken('');
      throw new Error(r.status === 401 ? '키가 맞지 않거나 만료되었습니다' : '키에 이 저장소의 Actions 쓰기 권한이 없습니다');
    }
    if (!r.ok) throw new Error('GitHub 응답 ' + r.status);
    // 새 데이터가 올라올 때까지 15초마다 확인 (보통 1~3분, 최대 8분)
    const t0 = Date.now();
    while (Date.now() - t0 < 8 * 60e3) {
      const sec = Math.round((Date.now() - t0) / 1000);
      note(`⚡ GitHub에서 새로 수집·번역 중… ${sec}초 (보통 1~3분)`);
      await new Promise(res => setTimeout(res, 15000));
      try {
        const d = await fetch(`data/${key}.json?t=${Date.now()}`, {cache: 'no-store'}).then(x => x.json());
        if (d.updated && d.updated !== before) {
          for (const k in cache) delete cache[k];          // 모든 지역 새로 받기
          cache[key] = {data: d, at: Date.now()};
          if (viewKey() === key) render(d); else load(true);
          note($('#meta').textContent + ' · ⚡ 방금 새로 수집됨');
          return;
        }
      } catch (e) { /* 다음 확인 때 다시 */ }
    }
    note('⚡ 수집이 평소보다 오래 걸립니다. 잠시 후 ↻ 를 눌러 주세요.');
  } catch (e) {
    note('⚡ 지금 수집 실패: ' + e.message);
    if (!getToken()) setTimeout(() => { $('#tokenInput').value = ''; $('#setup').showModal(); }, 600);
  } finally {
    collecting = false;
    btn.classList.remove('running'); btn.textContent = '⚡ 지금 수집';
  }
}
$('#collect').onclick = collectNow;
// 버튼을 길게 누르면 키 설정 화면 (키 바꾸기·지우기)
let pressTimer = 0;
$('#collect').addEventListener('pointerdown', () => { pressTimer = setTimeout(() => { pressTimer = -1; $('#setup').showModal(); }, 700); });
$('#collect').addEventListener('pointerup', () => clearTimeout(pressTimer));
$('#collect').addEventListener('click', e => { if (pressTimer === -1) { e.stopImmediatePropagation(); pressTimer = 0; } }, true);
$('#setup').addEventListener('close', () => {
  const v = $('#setup').returnValue;
  if (v === 'remove') { setToken(''); note('저장된 키를 지웠습니다.'); }
  if (v === 'save') {
    const t = $('#tokenInput').value.trim();
    if (!/^(github_pat_|ghp_)[A-Za-z0-9_]{20,}$/.test(t)) { note('키 형식이 맞지 않습니다 (github_pat_로 시작해야 함). ⚡ 를 다시 눌러 주세요.'); return; }
    setToken(t);
    collectNow();
  }
});
document.querySelectorAll('#regions .chip').forEach(x => x.classList.toggle('on', x.dataset.r === S.region));
markAiView();
setInterval(() => { if (!document.hidden) load(true); }, 3 * 60e3);
document.addEventListener('visibilitychange', () => { if (!document.hidden) load(false); });
load(false);

// 홈 화면 앱(PWA): 오프라인일 때도 마지막으로 본 화면을 보여주기 위한 서비스 워커
if ('serviceWorker' in navigator) navigator.serviceWorker.register('sw.js').catch(() => {});
