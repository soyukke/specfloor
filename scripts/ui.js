const byId = id => document.getElementById(id);
const steps = [...document.querySelectorAll('.steps li')];
const setup = byId('settings');
const pick = byId('pick');
const start = byId('start');
const report = byId('result');
const runningPanel = byId('running-panel');
const runningList = byId('running-list');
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
  if (id === latest && !closed && route !== 'exit' && route !== 'elevate') show(state);
  return state;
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
  const finishing = state.phase === 'finishing' || live.stage === 'finalizing';
  const measuring = live.stage === 'capture';
  byId('active-title').textContent = stopping ? '計測を中止しています' :
    finishing ? '計測結果をまとめています' : measuring ? 'ゲームを計測中' : '計測を準備しています';
  byId('instruction').textContent = stopping ? '計測を終了しています。' :
    finishing ? 'Steam ストア欄を作成しています。' :
      '普段どおりプレイして、ゲームを閉じると結果が出ます。';
  const elapsed = Number.isFinite(live.elapsed) ? live.elapsed : 0;
  const minutes = String(Math.floor(elapsed / 60)).padStart(2, '0');
  const seconds = String(elapsed % 60).padStart(2, '0');
  byId('elapsed').textContent = minutes + ':' + seconds;
  byId('finish').disabled = stopping || finishing || !measuring;
  byId('ram').textContent = format(live.ram, ' MiB', 0, 1048576);
  byId('vram').textContent = format(live.vram, ' MiB', 0, 1048576);
  byId('gpu').textContent = format(live.gpu, '%', 1);
  byId('live-fps').textContent = format(live.fps, '', 1);
  byId('metric-note').hidden = [live.ram, live.vram, live.gpu, live.fps].every(Number.isFinite);
  byId('cancel').disabled = stopping;
}

function format(value, unit, decimals, scale = 1) {
  return Number.isFinite(value) ? (value / scale).toLocaleString('ja-JP', { maximumFractionDigits: decimals }) + unit : '—';
}

function show(state) {
  const stage = ['stopping', 'finishing'].includes(state.phase) ? 'active' : state.phase;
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
  byId('admin-bar').hidden = Boolean(state.admin);
  const file = state.selected ? state.selected.split('\\').pop() : null;
  const attached = state.selectedPid > 0;
  pick.disabled = state.picking;
  pick.classList.toggle('primary', !file);
  pick.classList.toggle('secondary', Boolean(file));
  pick.textContent = state.picking ? 'ファイル選択中' : file ? '別の .exe を選ぶ' : 'ゲームの .exe を選ぶ';
  const label = attached
    ? '起動中にアタッチ: ' + (state.selectedTitle || file) + ' (PID ' + state.selectedPid + ')'
    : file || 'Windows 用のゲームを選んでください';
  byId('selected').textContent = label;
  byId('selected').title = state.selected || '';
  byId('selected').parentElement.classList.toggle('chosen', Boolean(file));
  byId('throttle').disabled = attached;
  if (attached) byId('throttle').checked = false;
  start.disabled = !file || state.picking;
  byId('fps-fix').hidden = !(stage === 'done' && state.needsFps);
  if (stage === 'active') renderLive(state);
  if (stage === 'done' && resultSequence !== state.sequence) {
    resultSequence = state.sequence;
    report.src = 'result?seq=' + encodeURIComponent(String(state.sequence));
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

async function loadProcesses() {
  runningList.textContent = '';
  const loading = document.createElement('div');
  loading.className = 'running-empty';
  loading.textContent = '起動中のウィンドウを取得しています…';
  runningList.append(loading);
  try {
    const response = await fetch('processes', { headers: { 'X-Specfloor': '1' }, cache: 'no-store' });
    if (!response.ok) throw new Error('Failed');
    const payload = await response.json();
    const items = Array.isArray(payload.processes) ? payload.processes : [];
    runningList.textContent = '';
    if (!items.length) {
      const empty = document.createElement('div');
      empty.className = 'running-empty';
      empty.textContent = '対象にできる起動中のゲームが見つかりませんでした。先にゲームを起動してから再読み込みしてください。';
      runningList.append(empty);
      return;
    }
    for (const item of items) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'running-item';
      const title = document.createElement('span');
      title.textContent = item.title || item.name;
      const meta = document.createElement('small');
      meta.textContent = item.name + ' · PID ' + item.pid;
      btn.append(title, meta);
      btn.addEventListener('click', async () => {
        runningPanel.hidden = true;
        await act('select-pid', { pid: item.pid, path: item.path, title: item.title });
      });
      runningList.append(btn);
    }
  } catch {
    runningList.textContent = '';
    const err = document.createElement('div');
    err.className = 'running-empty';
    err.textContent = 'プロセス一覧を取得できませんでした。';
    runningList.append(err);
  }
}

async function act(route, data = {}) {
  if (pending || closed) return;
  pending = true;
  try {
    const state = await request(route, data);
    if (route === 'exit') {
      closed = true;
      document.querySelector('main').replaceChildren();
      const ended = document.createElement('section');
      ended.className = 'card setup';
      ended.textContent = 'specfloor を終了しました。このウィンドウを閉じてください。';
      document.querySelector('main').append(ended);
      byId('exit').disabled = true;
      window.close();
    } else if (route === 'elevate' && !state.error) {
      closed = true;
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

pick.addEventListener('click', () => {
  runningPanel.hidden = true;
  act('pick');
});
byId('toggle-running').addEventListener('click', () => {
  runningPanel.hidden = !runningPanel.hidden;
  if (!runningPanel.hidden) loadProcesses();
});
byId('refresh-running').addEventListener('click', () => loadProcesses());
byId('elevate').addEventListener('click', () => act('elevate'));
byId('finish').addEventListener('click', () => act('finish'));
byId('cancel').addEventListener('click', () => act('cancel'));
byId('reset').addEventListener('click', () => act('reset'));
byId('exit').addEventListener('click', () => act('exit'));
setup.addEventListener('submit', event => {
  event.preventDefault();
  act('start', {
    fps: byId('fps').value,
    throttle: byId('throttle').checked
  });
});
byId('fps-fix').addEventListener('submit', event => {
  event.preventDefault();
  act('reestimate', { fps: byId('reestimate-fps').value });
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
