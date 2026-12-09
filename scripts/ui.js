const byId = id => document.getElementById(id);
const steps = [...document.querySelectorAll('.steps li')];
const setup = byId('settings');
const pick = byId('pick');
const start = byId('start');
const report = byId('result');
const runningPanel = byId('running-panel');
const runningList = byId('running-list');

const copy = {
  ja: {
    exit: '終了',
    step1: '準備',
    step2: '計測',
    step3: 'ストア欄',
    readyTitle: 'ゲームの動作環境を測る',
    readyIntro: 'Steam ストアに載せる最低・推奨動作環境の下書きを作ります。',
    adminTitle: '管理者権限なしで起動中',
    adminBody: '：表示 FPS の自動取得には管理者権限が必要です（このまま測って、終了後に体感 FPS を入力することもできます）。',
    elevate: '管理者として再起動',
    pickInitial: 'ゲームの .exe を選ぶ',
    pickOther: '別の .exe を選ぶ',
    picking: 'ファイル選択中',
    toggleRunning: '起動中のゲームから選ぶ',
    selectPrompt: 'Windows 用のゲームを選んでください',
    attachPrefix: '起動中にアタッチ: ',
    runningHint: 'Steam 連携やランチャー経由のゲームは起動後に選んでください',
    refresh: '再読み込み',
    loadingProcs: '起動中のウィンドウを取得しています…',
    emptyProcs: '対象にできる起動中のゲームが見つかりませんでした。先にゲームを起動してから再読み込みしてください。',
    errProcs: 'プロセス一覧を取得できませんでした。',
    advanced: '詳細設定',
    manualFps: '手動 FPS',
    manualFpsNote: '（未取得時のみ）',
    fpsPlaceholder: '任意',
    throttle: 'CPU を 50% に制限',
    start: '計測を始める',
    stoppingTitle: '計測を中止しています',
    finishingTitle: '計測結果をまとめています',
    measuringTitle: 'ゲームを計測中',
    preparingTitle: '計測を準備しています',
    stoppingDesc: '計測を終了しています。',
    finishingDesc: 'Steam ストア欄を作成しています。',
    playingDesc: '普段どおりプレイして、ゲームを閉じると結果が出ます。',
    elapsedLabel: '経過時間',
    gpuLoad: 'GPU 負荷',
    metricNote: '「—」は取得待ちまたは未取得です。',
    actionNote: 'ここで計測を終えるとゲームも閉じます。中止すると結果は残りません。',
    finish: '計測を終えて結果を見る',
    cancel: '中止',
    doneTitle: 'Steam ストアの動作環境',
    fpsFixTitle: '表示 FPS を自動取得できませんでした',
    fpsFixBody: '：プレイ中の体感 FPS を入力すると、再プレイなしで CPU・GPU 候補を再計算できます。',
    reestimatePlaceholder: '例: 60',
    reestimateBtn: 'この FPS で再計算',
    reset: 'もう一度測る',
    download: 'HTML レポートを保存',
    relaunchPrefix: 'Steam 等から起動し直されたゲームを検出しました：',
    relaunchBtn: 'この起動中ゲームを計測する',
    diagSummary: '診断ログを表示（Issue 報告用）',
    copyDiag: '診断情報をコピー',
    copiedDiag: 'コピーしました',
    copyFailed: 'コピーできませんでした。テキストを選択してコピーしてください。',
    endedText: 'specfloor を終了しました。このウィンドウを閉じてください。',
    actionFailed: '操作を完了できませんでした。もう一度お試しください。',
    connLost: 'specfloor に接続できません。アプリを開き直してください。',
    errors: {
      pid_exited: '選択したゲームはすでに終了しています。一覧を再読み込みしてください。',
      pid_unreadable: '選択したゲームを参照できませんでした。',
      elevate_missing: 'Specfloor UI.exe が見つかりませんでした。管理者として手動起動してください。',
      elevate_cancelled: '管理者権限での再起動がキャンセルされました。このまま計測して、終了後に体感 FPS を入力することもできます。',
      fps_range: 'FPS は 1〜1000 の数値で入力してください。',
      reestimate_missing: '再計算に必要な計測データが見つかりませんでした。',
      reestimate_failed: '再計算に失敗しました。入力値を確認してください。',
      invalid_exe: 'この PC にあるゲームの .exe を選んでください。',
      pid_missing: '選択したゲームが見つかりませんでした。起動し直して再選択してください。',
      invalid_options: '詳細設定の入力値を確認してください。',
      launch_failed: '計測を起動できませんでした。ZIP を展開し直してお試しください。',
      timeout: '計測が時間内に終わりませんでした。',
      cancelled: '計測を中止しました。',
      insufficient_samples: 'ゲーム画面の計測データが足りませんでした。起動後に数秒プレイしてから、ゲームを閉じてください。Steam から起動し直された場合は「起動中のゲームから選ぶ」をお試しください。',
      capture_failed: '計測できませんでした。ゲームが起動するか確認してください。'
    }
  },
  en: {
    exit: 'Exit',
    step1: 'Setup',
    step2: 'Capture',
    step3: 'Store Draft',
    readyTitle: 'Measure Game Requirements',
    readyIntro: 'Draft Minimum and Recommended Steam store requirements from real gameplay.',
    adminTitle: 'Running without Administrator rights',
    adminBody: ': Administrator rights are needed for automatic ETW FPS capture (you can still measure now and enter observed FPS afterward).',
    elevate: 'Restart as Administrator',
    pickInitial: 'Choose game .exe',
    pickOther: 'Choose another .exe',
    picking: 'Selecting file…',
    toggleRunning: 'Attach to running game',
    selectPrompt: 'Select a Windows game executable',
    attachPrefix: 'Attach to running: ',
    runningHint: 'For Steam-restarting or launcher games, launch the game first and pick it here',
    refresh: 'Refresh',
    loadingProcs: 'Listing running windows…',
    emptyProcs: 'No eligible running game windows found. Launch the game first and click Refresh.',
    errProcs: 'Could not read running processes.',
    advanced: 'Advanced',
    manualFps: 'Manual FPS',
    manualFpsNote: '(used only if FPS is unavailable)',
    fpsPlaceholder: 'Optional',
    throttle: 'Limit CPU to 50%',
    start: 'Start Capture',
    stoppingTitle: 'Stopping capture',
    finishingTitle: 'Building report',
    measuringTitle: 'Capturing gameplay',
    preparingTitle: 'Preparing capture',
    stoppingDesc: 'Cancelling capture.',
    finishingDesc: 'Generating Steam store requirements.',
    playingDesc: 'Play normally, then close the game to see the results.',
    elapsedLabel: 'Elapsed',
    gpuLoad: 'GPU Load',
    metricNote: '"—" means waiting for samples or unavailable.',
    actionNote: 'Finishing here also closes the launched game. Cancelling discards the capture.',
    finish: 'Finish and View Results',
    cancel: 'Cancel',
    doneTitle: 'Steam Store Requirements',
    fpsFixTitle: 'Displayed FPS could not be captured automatically',
    fpsFixBody: ': Enter your observed FPS to re-estimate CPU & GPU tiers without replaying.',
    reestimatePlaceholder: 'e.g. 60',
    reestimateBtn: 'Re-estimate with this FPS',
    reset: 'Measure Again',
    download: 'Save HTML Report',
    relaunchPrefix: 'Detected relaunched game window: ',
    relaunchBtn: 'Measure running game',
    diagSummary: 'Show diagnostics (for bug reports)',
    copyDiag: 'Copy diagnostics',
    copiedDiag: 'Copied',
    copyFailed: 'Copy failed. Select the text and press Ctrl+C.',
    endedText: 'specfloor has exited. You can close this window.',
    actionFailed: 'Could not complete the action. Please try again.',
    connLost: 'Lost connection to specfloor. Please reopen the app.',
    errors: {
      pid_exited: 'The selected game has already exited. Refresh the list and try again.',
      pid_unreadable: 'Could not access the selected game process.',
      elevate_missing: 'Specfloor UI.exe was not found. Please launch it as Administrator manually.',
      elevate_cancelled: 'Administrator restart was cancelled. You can still measure now and enter observed FPS afterward.',
      fps_range: 'Enter an FPS value between 1 and 1000.',
      reestimate_missing: 'Measurement data required for re-estimation was not found.',
      reestimate_failed: 'Re-estimation failed. Check the input value and try again.',
      invalid_exe: 'Select a local Windows game .exe file.',
      pid_missing: 'The selected game process was not found. Relaunch it and select again.',
      invalid_options: 'Check the advanced settings input.',
      launch_failed: 'Could not start capture. Try extracting the ZIP archive again.',
      timeout: 'Capture timed out before completing.',
      cancelled: 'Capture cancelled.',
      insufficient_samples: 'Not enough game-screen samples were collected. Play for a few seconds before closing the game. If Steam relaunched the game, use "Attach to running game".',
      capture_failed: 'Capture failed. Verify that the game launches normally.'
    }
  }
};

function detectLang() {
  try {
    const saved = localStorage.getItem('specfloor_lang');
    if (saved === 'ja' || saved === 'en') return saved;
  } catch {}
  return (navigator.language || '').toLowerCase().startsWith('ja') ? 'ja' : 'en';
}

let lang = detectLang();
let lastState = null;
let shown;
let resultSequence;
let pending = false;
let closed = false;
let reportObserver;
let latest = 0;

function t(key) {
  return copy[lang][key] || copy.ja[key] || '';
}

function applyLang() {
  document.documentElement.lang = lang;
  byId('ui-ja').setAttribute('aria-pressed', String(lang === 'ja'));
  byId('ui-en').setAttribute('aria-pressed', String(lang === 'en'));
  for (const el of document.querySelectorAll('[data-i18n]')) {
    el.textContent = t(el.dataset.i18n);
  }
  byId('fps').placeholder = t('fpsPlaceholder');
  byId('reestimate-fps').placeholder = t('reestimatePlaceholder');
  byId('copy-diag-status').textContent = '';
  if (report.contentWindow) {
    try { report.contentWindow.postMessage('lang:' + lang, '*'); } catch {}
  }
  if (lastState) show(lastState);
}

function setLang(next) {
  if (next !== 'ja' && next !== 'en') return;
  lang = next;
  try { localStorage.setItem('specfloor_lang', next); } catch {}
  applyLang();
}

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

function resolveError(state) {
  if (!state.error && !state.errorCode) return '';
  if (state.errorCode && copy[lang].errors[state.errorCode]) return copy[lang].errors[state.errorCode];
  return state.error || '';
}

function notify(message, diagnostics = null, relaunch = null) {
  const box = byId('notice-box');
  const notice = byId('notice');
  notice.textContent = message || '';
  const diagBox = byId('diag-box');
  if (diagnostics) {
    byId('diag-text').textContent = diagnostics;
    diagBox.hidden = false;
  } else {
    byId('diag-text').textContent = '';
    diagBox.hidden = true;
    diagBox.open = false;
  }
  const relaunchBar = byId('relaunch-bar');
  if (relaunch && relaunch.pid) {
    byId('relaunch-text').textContent = t('relaunchPrefix') + (relaunch.title || relaunch.name) + ' (PID ' + relaunch.pid + ')';
    relaunchBar.hidden = false;
  } else {
    relaunchBar.hidden = true;
  }
  box.hidden = !message && !diagnostics && !relaunch;
}

function renderLive(state) {
  let live = {};
  try { live = JSON.parse(state.live) || {}; } catch {}
  const stopping = state.phase === 'stopping';
  const finishing = state.phase === 'finishing' || live.stage === 'finalizing';
  const measuring = live.stage === 'capture';
  byId('active-title').textContent = stopping ? t('stoppingTitle') :
    finishing ? t('finishingTitle') : measuring ? t('measuringTitle') : t('preparingTitle');
  byId('instruction').textContent = stopping ? t('stoppingDesc') :
    finishing ? t('finishingDesc') : t('playingDesc');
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
  const locale = lang === 'ja' ? 'ja-JP' : 'en-US';
  return Number.isFinite(value) ? (value / scale).toLocaleString(locale, { maximumFractionDigits: decimals }) + unit : '—';
}

function show(state) {
  lastState = state;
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
  notify(resolveError(state), state.diagnostics, state.relaunchCandidate);
  byId('admin-bar').hidden = Boolean(state.admin);
  const file = state.selected ? state.selected.split('\\').pop() : null;
  const attached = state.selectedPid > 0;
  pick.disabled = state.picking;
  pick.classList.toggle('primary', !file);
  pick.classList.toggle('secondary', Boolean(file));
  pick.textContent = state.picking ? t('picking') : file ? t('pickOther') : t('pickInitial');
  const label = attached
    ? t('attachPrefix') + (state.selectedTitle || file) + ' (PID ' + state.selectedPid + ')'
    : file || t('selectPrompt');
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
    report.src = 'result?seq=' + encodeURIComponent(String(state.sequence)) + '&lang=' + lang;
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
  loading.textContent = t('loadingProcs');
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
      empty.textContent = t('emptyProcs');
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
    err.textContent = t('errProcs');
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
      ended.textContent = t('endedText');
      document.querySelector('main').append(ended);
      byId('exit').disabled = true;
      window.close();
    } else if (route === 'elevate' && !state.error) {
      closed = true;
      window.close();
    }
    return state;
  } catch {
    notify(t('actionFailed'));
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
  try { report.contentWindow.postMessage('lang:' + lang, '*'); } catch {}
  reportObserver?.disconnect();
  reportObserver = new ResizeObserver(() => {
    report.style.height = Math.ceil(main.getBoundingClientRect().height + 2) + 'px';
  });
  reportObserver.observe(main);
});

byId('ui-ja').addEventListener('click', () => setLang('ja'));
byId('ui-en').addEventListener('click', () => setLang('en'));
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
byId('relaunch-btn').addEventListener('click', async () => {
  const cand = lastState && lastState.relaunchCandidate;
  if (!cand) return;
  const selectedState = await act('select-pid', { pid: cand.pid, path: cand.path, title: cand.title });
  if (selectedState && !selectedState.error) {
    await act('start', { fps: byId('fps').value, throttle: false });
  }
});
byId('copy-diag').addEventListener('click', async () => {
  const text = byId('diag-text').textContent;
  if (!text) return;
  const status = byId('copy-diag-status');
  let ok = false;
  try {
    await navigator.clipboard.writeText(text);
    ok = true;
  } catch {
    const sel = window.getSelection();
    const range = document.createRange();
    range.selectNodeContents(byId('diag-text'));
    sel.removeAllRanges();
    sel.addRange(range);
    try { ok = document.execCommand('copy'); } catch {}
    if (ok) sel.removeAllRanges();
  }
  status.textContent = ok ? t('copiedDiag') : t('copyFailed');
});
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

applyLang();

async function poll() {
  if (closed) return;
  if (!pending) {
    try { await request('status'); }
    catch { if (!pending) notify(t('connLost')); }
  }
  setTimeout(poll, 650);
}
poll();
