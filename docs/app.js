/* G20 속보 웹앱: GitHub에서 30분마다 만들어 두는 data/g20.json 을 읽어 보여준다.
 * (수집·같은 사건 묶기·속보 50개 고르기·헤드라인 번역은 서버 쪽 collector/collect.py 가 처리) */
'use strict';

const DATA_URL = 'data/g20.json';
let current = null;        // 마지막으로 받은 데이터
let fetchedAt = 0;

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
  $('#refresh').classList.add('busy');
  try {
    const r = await fetch(`${DATA_URL}?t=${Math.floor(Date.now() / 60e3)}`, {cache: 'no-cache'});
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const data = await r.json();
    current = data; fetchedAt = Date.now();
    if (token === loadToken) render(data);
  } catch (e) {
    if (token === loadToken && !current) $('#list').innerHTML = `<div class="empty">불러오기 실패 (${esc(e.message)})<br>인터넷 연결을 확인하고 ↻ 를 눌러 주세요.</div>`;
  } finally { if (token === loadToken) $('#refresh').classList.remove('busy'); }
}

function render(d) {
  const st = d.stories || [], C = d.countries || {};
  const upd = Date.parse(d.updated) / 1000;
  const nations = new Set(st.map(s => s.c[0])).size;
  $('#meta').textContent = `G20 속보 ${st.length}개 · ${nations}개국 · 매체 ${d.ok}/${d.total} · ${ago(upd)} 업데이트 (30분마다)` +
    (d.translation_paused ? ' · 일부 번역 대기 중' : '');
  if (!st.length) { $('#list').innerHTML = '<div class="empty">속보가 없습니다.</div>'; return; }
  $('#list').innerHTML = st.map(s => {
    const where = s.c.map(c => C[c] ? `${C[c].flag} ${esc(C[c].name)}` : esc(c)).join(' · ');
    return `<article class="story">
      <div class="when"><span class="rg">${where}</span>${s.b ? '<span class="badge">속보</span>' : ''}
        <time>${fmt(s.time)} · ${ago(s.time)}</time>
        ${s.cats.map(x => `<span class="cat">${esc(x)}</span>`).join('')}</div>
      <a class="title" href="${esc(safeUrl(s.l))}" target="_blank" rel="noopener">${esc(s.k || s.t)}</a>
      <div class="orig">${esc(s.t)}</div>
      <div class="src">${esc(s.s)}${s.n > 1 ? ` 외 ${s.n - 1}개 매체 보도` : ''}</div>
    </article>`;
  }).join('') + `<div class="more">속보 표시·여러 매체 보도·국회/국방 발표를 골라 최신순 50개 (나라별 최대 5개)<br>
    기사를 한국어로 보려면 크롬 기사 화면에서 ⋮ → 번역 → '항상 번역'을 한 번 켜 두세요</div>`;
}

$('#orig').onclick = () => { document.body.classList.toggle('show-orig'); $('#orig').classList.toggle('on'); };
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
  if (!token) { openSetup(); return; }
  collecting = true;
  const btn = $('#collect');
  btn.classList.add('running'); btn.textContent = '⚡ 수집 중…';
  const before = current ? current.updated : '';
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
        const d = await fetch(`${DATA_URL}?t=${Date.now()}`, {cache: 'no-store'}).then(x => x.json());
        if (d.updated && d.updated !== before) {
          current = d; fetchedAt = Date.now();
          render(d);
          note($('#meta').textContent + ' · ⚡ 방금 새로 수집됨');
          return;
        }
      } catch (e) { /* 다음 확인 때 다시 */ }
    }
    note('⚡ 수집이 평소보다 오래 걸립니다. 잠시 후 ↻ 를 눌러 주세요.');
  } catch (e) {
    note('⚡ 지금 수집 실패: ' + e.message);
    if (!getToken()) setTimeout(openSetup, 600);
  } finally {
    collecting = false;
    btn.classList.remove('running'); btn.textContent = '⚡ 지금 수집';
  }
}
// 키 설정 화면 열기. returnValue를 비워 두어야 뒤로 가기·Esc로 닫을 때
// 지난번 버튼 값('save' 등)이 남아 있다가 다시 실행되지 않는다.
function openSetup() {
  if ($('#setup').open) return;
  $('#tokenInput').value = '';
  $('#setup').returnValue = '';
  $('#setup').showModal();
}
$('#collect').onclick = collectNow;
// 버튼을 길게 누르면 키 설정 화면 (키 바꾸기·지우기)
let pressTimer = 0;
$('#collect').addEventListener('pointerdown', () => { pressTimer = setTimeout(() => { pressTimer = -1; openSetup(); }, 700); });
['pointerup', 'pointercancel', 'pointerleave'].forEach(ev =>
  $('#collect').addEventListener(ev, () => { if (pressTimer !== -1) clearTimeout(pressTimer); }));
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
// 서버는 30분마다 새로 만들므로 화면은 5분마다 확인
setInterval(() => { if (!document.hidden) load(true); }, 5 * 60e3);
document.addEventListener('visibilitychange', () => { if (!document.hidden) load(false); });
load(false);

// 홈 화면 앱(PWA): 오프라인일 때도 마지막으로 본 화면을 보여주기 위한 서비스 워커
if ('serviceWorker' in navigator) navigator.serviceWorker.register('sw.js').catch(() => {});
