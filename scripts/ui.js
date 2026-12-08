const byId = id => document.getElementById(id);
const steps = [...document.querySelectorAll('.steps li')];
const setup = byId('settings');
const pick = byId('pick');
const start = byId('start');
const report = byId('result');
let shown;
let resultSequence;
let pending = false;
let closed = false;
let reportObserver;
let latest = 0;

async function request(route, data) {
  const id = ++latest;
  const options = { headers: { 'X-Specfloor': '1' }, cache: 'no-store' };
  if (data !== undefined) {
    options.method = 'POST';
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(data);
  }
  const response = await fetch(route, options);
  if (!response.ok) throw new Error('Request failed');
  const state = await response.json();
  if (id === latest && !closed && route !== 'exit') show(state);
}

function notify(message) {
  const notice = byId('notice');
  notice.textContent = message || '';
  notice.hidden = !message;
}

function renderLive(state) {
  let live = {};
  try { live = JSON.parse(state.live) || {}; } catch {}
  const stopping = state.phase === 'stopping';
  const measuring = live.stage === 'capture';
  const finishing = live.stage === 'finalizing';
  byId('active-title').textContent = stopping ? '計測を中止しています' :
    finishing ? '計測結果をまとめています' : measuring ? 'ゲームを計測中' :
      live.stage === 'warmup' ? 'ウォームアップ中' : '計測を準備しています';
  byId('instruction').textContent = stopping ? 'ゲームを閉じています。' :
    finishing ? 'Steam ストア欄を作成しています。' :
      measuring ? 'ゲーム画面で普段どおり ' + live.total + ' 秒ほど操作してください。' :
        'ゲームが開いたら普段どおりに操作してください。';
  const value = Number.isFinite(live.remaining) ? live.remaining : null;
  byId('remaining').textContent = value ?? '—';
  const percent = value === null || !live.total ? 0 : Math.round(100 * (live.total - value) / live.total);
  byId('ring').style.setProperty('--progress', percent + '%');
  byId('ring').setAttribute('aria-valuenow', String(percent));
  byId('ram').textContent = format(live.ram, ' MiB', 0, 1048576);
  byId('vram').textContent = format(live.vram, ' MiB', 0, 1048576);
  byId('gpu').textContent = format(live.gpu, '%', 1);
  byId('live-fps').textContent = format(live.fps, '', 1);
  byId('cancel').disabled = stopping;
}

function format(value, unit, decimals, scale = 1) {
  return Number.isFinite(value) ? (value / scale).toLocaleString('ja-JP', { maximumFractionDigits: decimals }) + unit : '—';
}

function show(state) {
  const stage = state.phase === 'stopping' ? 'active' : state.phase;
  const changed = shown !== stage;
  shown = stage;
  const group = ['ready', 'active', 'done'];
  group.forEach((name, i) => {
    byId(name).hidden = name !== stage;
    steps[i].classList.toggle('complete', i < group.indexOf(stage));
    if (name === stage) steps[i].setAttribute('aria-current', 'step');
    else steps[i].removeAttribute('aria-current');
  });
  notify(state.error);
  const file = state.selected ? state.selected.split('\\').pop() : null;
  pick.disabled = state.picking;
  pick.classList.toggle('primary', !file);
  pick.classList.toggle('secondary', Boolean(file));
  pick.textContent = state.picking ? 'ファイル選択中' : file ? '別の .exe を選ぶ' : 'ゲームの .exe を選ぶ';
  byId('selected').textContent = file || 'Windows 用のゲームを選んでください';
  byId('selected').title = state.selected || '';
  byId('selected').parentElement.classList.toggle('chosen', Boolean(file));
  start.disabled = !file || state.picking;
  if (stage === 'active') renderLive(state);
  if (stage === 'done' && resultSequence !== state.sequence) {
    resultSequence = state.sequence;
    report.src = 'result';
  }
  if (changed && stage !== 'done') {
    reportObserver?.disconnect();
    report.removeAttribute('src');
  }
  if (changed && (stage !== 'ready' || document.activeElement !== document.body)) {
    byId(stage + '-title').focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }
}

async function act(route, data = {}) {
  if (pending || closed) return;
  pending = true;
  try {
    await request(route, data);
    if (route === 'exit') {
      closed = true;
      document.querySelector('main').replaceChildren();
      const ended = document.createElement('section');
      ended.className = 'card setup';
      ended.textContent = 'specfloor を終了しました。このウィンドウを閉じてください。';
      document.querySelector('main').append(ended);
      byId('exit').disabled = true;
      window.close();
    }
  } catch {
    notify('操作を完了できませんでした。もう一度お試しください。');
  } finally {
    pending = false;
  }
}

report.addEventListener('load', () => {
  if (shown !== 'done' || !report.contentDocument) return;
  const main = report.contentDocument.querySelector('main');
  if (!main) return;
  main.style.padding = '0 0 4px';
  main.querySelector('.hero').style.display = 'none';
  reportObserver?.disconnect();
  reportObserver = new ResizeObserver(() => {
    report.style.height = Math.ceil(main.getBoundingClientRect().height + 2) + 'px';
  });
  reportObserver.observe(main);
});

pick.addEventListener('click', () => act('pick'));
byId('cancel').addEventListener('click', () => act('cancel'));
byId('reset').addEventListener('click', () => act('reset'));
byId('exit').addEventListener('click', () => act('exit'));
byId('duration').addEventListener('input', () => {
  start.textContent = (byId('duration').value || '30') + ' 秒で計測する';
});
setup.addEventListener('submit', event => {
  event.preventDefault();
  act('start', {
    warmup: byId('warmup').value,
    duration: byId('duration').value,
    fps: byId('fps').value,
    throttle: byId('throttle').checked
  });
});

async function poll() {
  if (closed) return;
  if (!pending) {
    try { await request('status'); }
    catch { if (!pending) notify('specfloor に接続できません。アプリを開き直してください。'); }
  }
  setTimeout(poll, 650);
}
poll();
