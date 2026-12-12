/* AI Agent Team defense deck: navigation, speaker view and the interactive slides. No network access. */
(() => {
  'use strict';
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const params = new URLSearchParams(location.search);
  const slides = $$('.slide');
  const num = (sel) => { const el = document.querySelector(sel); return el ? slides.indexOf(el.closest('.slide')) + 1 : -1; };
  const channel = 'BroadcastChannel' in window ? new BroadcastChannel('aat-deck') : null;

  const STOPS = [
    ['idea', 'Idea', 'var(--ink)'], ['planning', 'Planning', 'var(--plan)'], ['approval', 'Approval', 'var(--gate)'],
    ['development', 'Development', 'var(--dev)'], ['quality', 'Quality', 'var(--qa)'],
    ['platform', 'Platform', 'var(--ink)'], ['delivery', 'Delivery', 'var(--ok)'],
  ];
  const railHTML = STOPS.map(([k, label], i) => (i ? '<span class="seg" data-seg="' + i + '"></span>' : '') +
    '<span class="stop" data-k="' + k + '"><i></i>' + label + '</span>').join('');

  function paintRail(rail, stage) {
    const at = stage === 'complete' ? STOPS.length : STOPS.findIndex(([k]) => k === stage);
    rail.style.visibility = at < 0 ? 'hidden' : 'visible';
    if (at === STOPS.length) rail.style.setProperty('--accent', 'var(--ok)');
    $$('.stop', rail).forEach((el, i) => {
      el.classList.toggle('done', i < at);
      el.classList.toggle('now', i === at);
      if (i === at) rail.style.setProperty('--accent', STOPS[i][2]);
    });
    $$('.seg', rail).forEach((el) => el.classList.toggle('done', Number(el.dataset.seg) <= at));
  }

  /* ---------- Demo project data (DeadlineDesk Live by default; another page may set window.DECK_DATA) ---------- */
  const D = Object.assign({
    name: 'DeadlineDesk Live',
    brief: '> Build DeadlineDesk Live, a local tracker for university deliverables…',
    model: 'qwen3.5:9b',
    reqRange: 'REQ-01 … REQ-09',
    design: 'design contract: 1 collection, board grouped by Status · 9/9 traced',
    version: 4,
    digest: '07f8b47fdcba7d6121a5a3300ee52f8972b9e273491973d0865763d5045e2d19',
    files: 10,
    checks: '10 passed in 0.29s',
    checksShort: '10 / 10 passed',
    gateLine: 'build refused before approval (HTTP 409)',
    providerUse: 'DeadlineDesk Live; no cloud key, nothing leaves the machine',
    reqs: [
      ['REQ-01', 'Deliverables collection with required Title, Owner and Status (To do, In progress, Complete) and an optional Due Date.', 'Deliverables', 'Create, edit, delete; input validation', 'title, owner, status, due_date', 'DD-01, DD-02, DD-03, DD-07', 'Create, edit and delete records; validate required fields; the status selector moves cards between columns.'],
      ['REQ-02', 'Home page links to a Deliverables board with a Kanban-style layout grouped by Status.', 'Home and Deliverables', 'Navigation; board layout', 'status', 'DD-01, DD-03', 'Home navigation routes to the board; cards appear in To do, In progress and Complete columns.'],
      ['REQ-03', 'Search across all current fields, including Title, with case-insensitive substring matching.', 'Deliverables', 'Search', 'all fields', 'DD-04', 'Matching ignores case; clearing the search restores all records for the active status filter.'],
      ['REQ-04', 'Filter by one Status value at a time, or show All records.', 'Deliverables', 'Filter', 'status', 'DD-04', 'One status limits the board within the search results; All records removes the restriction.'],
      ['REQ-05', 'Export all current records as CSV.', 'Deliverables', 'CSV export', 'title, owner, status, due_date', 'DD-04', 'The export contains every current record, whatever search or filter is visible.'],
      ['REQ-06', 'Session storage: reloading the same preview keeps records; a new preview starts empty.', 'Deliverables', 'Persistence', 'all records', 'DD-03, DD-08', 'Refreshing keeps the records; closing and starting a new preview gives an empty board.'],
      ['REQ-07', 'Delete a deliverable only after a confirmation dialog.', 'Deliverables', 'Delete with confirmation', 'title', 'DD-07', 'Delete shows a confirmation; cancel keeps the card, confirm removes it.'],
      ['REQ-08', 'Keyboard support for form controls and board interactions.', 'Deliverables', 'Page layout', 'n/a', 'DD-05', 'Tab moves between fields, Enter submits, Escape closes dialogs, focus stays visible.'],
      ['REQ-09', 'Responsive design for narrow screens with comfortable density.', 'Deliverables', 'Page layout', 'n/a', 'DD-05', 'Columns stack on a phone; controls stay usable; no horizontal scrolling.'],
    ],
    cases: [
      ['DD-01', 'Create a card without a due date', 'One new card appears in the To do lane.'],
      ['DD-02', 'Save without an owner', 'The input is rejected with feedback and no card is added.'],
      ['DD-03', 'Mark Complete, then reload', 'The card moves lanes and stays Complete after reload.'],
      ['DD-04', 'Search, filter, export CSV', 'Only the matching card is visible; the CSV holds both records.'],
      ['DD-05', 'Keyboard only, then 390 px', 'Every control is reachable; no horizontal scrolling on a phone.'],
      ['DD-06', 'Download and check the ZIP', 'Plan, Quality result, guides and file hashes all match the run.'],
      ['DD-07', 'Edit, then delete twice', 'Edits show; cancel keeps the card, confirm removes it.'],
      ['DD-08', 'Start a new preview session', 'The new session starts empty.'],
    ],
    shotUrls: [
      '127.0.0.1:8000/?project=de8d2e56…  ·  workspace',
      '127.0.0.1:8000/?project=de8d2e56…  ·  Plan & approval',
      '127.0.0.1:8000/?project=de8d2e56…  ·  Quality results',
      '127.0.0.1:8002/sessions/…/view/#deliverables  ·  isolated preview',
      '127.0.0.1:8002/sessions/…/view/  ·  390 px',
    ],
  }, window.DECK_DATA || {});

  /* ---------- Speaker view ---------- */
  if (params.has('speaker')) {
    document.body.className = 'speaker';
    document.body.innerHTML = '<div class="spk"><section><div class="who" id="s-who"></div><h1 id="s-title"></h1>' +
      '<div class="n" id="s-notes"></div></section><aside><div class="timer" id="s-timer">00:00</div>' +
      '<div class="who" id="s-pos"></div><div class="next">Next<b id="s-next"></b></div>' +
      '<div class="ctl"><button id="s-prev">Previous</button><button id="s-nextbtn">Next</button></div>' +
      '<div class="ctl"><button id="s-reset">Reset timer</button></div></aside></div>';
    const data = slides.map((s) => ({ title: s.dataset.title, who: s.dataset.presenter || '', notes: ($('.notes', s) || {}).textContent || '' }));
    let start = Date.now();
    const show = (i) => {
      const d = data[i]; if (!d) return;
      $('#s-title').textContent = d.title; $('#s-who').textContent = d.who ? d.who + ' presents' : '';
      $('#s-notes').textContent = d.notes.trim(); $('#s-pos').textContent = 'Slide ' + (i + 1) + ' of ' + data.length;
      $('#s-next').textContent = data[i + 1] ? data[i + 1].title + (data[i + 1].who ? ' · ' + data[i + 1].who : '') : 'End';
    };
    show(0);
    setInterval(() => { const t = Math.floor((Date.now() - start) / 1000); $('#s-timer').textContent = String(Math.floor(t / 60)).padStart(2, '0') + ':' + String(t % 60).padStart(2, '0'); }, 500);
    if (channel) {
      channel.onmessage = (e) => { if (e.data && e.data.type === 'slide') show(e.data.index); };
      channel.postMessage({ type: 'hello' });
    }
    $('#s-prev').onclick = () => channel && channel.postMessage({ type: 'go', delta: -1 });
    $('#s-nextbtn').onclick = () => channel && channel.postMessage({ type: 'go', delta: 1 });
    $('#s-reset').onclick = () => { start = Date.now(); };
    document.addEventListener('keydown', (e) => {
      if (['ArrowRight', 'PageDown', ' '].includes(e.key)) { e.preventDefault(); channel && channel.postMessage({ type: 'go', delta: 1 }); }
      if (['ArrowLeft', 'PageUp'].includes(e.key)) { e.preventDefault(); channel && channel.postMessage({ type: 'go', delta: -1 }); }
    });
    return;
  }

  /* ---------- Stage scaling and navigation ---------- */
  const stage = $('#stage');
  const rail = $('#rail');
  rail.innerHTML = railHTML;
  function fit() {
    const s = Math.min(window.innerWidth / 1920, window.innerHeight / 1080);
    stage.style.transform = 'translate(-50%, -50%) scale(' + s + ')';
  }
  window.addEventListener('resize', fit);
  fit();

  let index = 0;
  const hooks = {};

  /* ---------- 3D scenes: created once, rendered only on their own slide ---------- */
  const slideScenes = {};
  let has3d = !!(window.AATScenes && AATScenes.webgl());
  stage.classList.toggle('has3d', has3d);
  function addScene(n, make) {
    if (!has3d) return null;
    try { const sc = make(); (slideScenes[n] = slideScenes[n] || []).push(sc); return sc; }
    catch (err) { console.warn('3D scene unavailable', err); has3d = false; return null; }
  }
  const hero = addScene(num('#hero3d'), () => AATScenes.factory($('#hero3d'), { mode: 'hero', intro: true }));
  const finale = addScene(num('#finale3d'), () => AATScenes.factory($('#finale3d'), { mode: 'hero', labels: false, confetti: true, intro: true, viewWidth: 23 }));
  const arch3d = addScene(num('#arch3d'), () => AATScenes.architecture($('#arch3d'), { onPick: (k) => pickArch(k) }));
  const pipe = addScene(num('#pipe3d'), () => AATScenes.factory($('#pipe3d'), { mode: 'pipeline' }));
  const sand = addScene(num('#sand3d'), () => AATScenes.sandbox($('#sand3d')));
  if (!has3d) Object.values(slideScenes).flat().forEach((sc) => sc.stop());
  stage.classList.toggle('has3d', has3d);
  function runScenes(n) {
    Object.entries(slideScenes).forEach(([k, list]) => list.forEach((sc) => (Number(k) === n && has3d ? sc.start() : sc.stop())));
  }

  function go(i) {
    i = Math.max(0, Math.min(slides.length - 1, i));
    slides.forEach((s, n) => { s.classList.toggle('active', n === i); s.setAttribute('aria-hidden', n === i ? 'false' : 'true'); });
    index = i;
    const s = slides[i];
    paintRail(rail, s.dataset.stage);
    stage.classList.toggle('no-rail', s.dataset.stage === 'none');
    $('#counter').innerHTML = '<b>' + (i + 1) + '</b> / ' + slides.length;
    $('#progress').style.width = ((i + 1) / slides.length * 100) + '%';
    history.replaceState(null, '', '#' + (i + 1));
    $('#notes-title').textContent = (i + 1) + '. ' + s.dataset.title;
    $('#notes-body').textContent = (($('.notes', s) || {}).textContent || '').trim();
    if (channel) channel.postMessage({ type: 'slide', index: i });
    const hook = hooks[i + 1];
    if (hook) hook();
    runScenes(i + 1);
    if (i === 0 && hero) hero.intro();
    if (i === slides.length - 1 && finale) finale.intro();
  }
  if (channel) channel.onmessage = (e) => {
    if (!e.data) return;
    if (e.data.type === 'go') go(index + e.data.delta);
    if (e.data.type === 'hello') channel.postMessage({ type: 'slide', index });
  };

  document.addEventListener('keydown', (e) => {
    const tag = (e.target.tagName || '').toLowerCase();
    const onControl = ['button', 'input', 'label'].includes(tag);
    if (e.altKey || e.ctrlKey || e.metaKey) return;
    if (['ArrowRight', 'PageDown'].includes(e.key) || (e.key === ' ' && !onControl)) { e.preventDefault(); go(index + 1); }
    else if (['ArrowLeft', 'PageUp'].includes(e.key)) { e.preventDefault(); go(index - 1); }
    else if (e.key === 'Home') go(0);
    else if (e.key === 'End') go(slides.length - 1);
    else if (e.key === 'n' || e.key === 'N') $('#notes-drawer').classList.toggle('open');
    else if (e.key === 's' || e.key === 'S') window.open(location.pathname + '?speaker', 'aat-speaker', 'width=1100,height=720');
    else if (e.key === 'f' || e.key === 'F') { if (document.fullscreenElement) document.exitFullscreen(); else document.documentElement.requestFullscreen().catch(() => {}); }
    else if (e.key === 'Escape') $('#notes-drawer').classList.remove('open');
  });
  let touchX = null;
  document.addEventListener('touchstart', (e) => { touchX = e.touches[0].clientX; }, { passive: true });
  document.addEventListener('touchend', (e) => {
    if (touchX === null) return;
    const dx = e.changedTouches[0].clientX - touchX;
    if (Math.abs(dx) > 60) go(index + (dx < 0 ? 1 : -1));
    touchX = null;
  });

  /* ---------- 3: pipeline replay ---------- */
  const flowSteps = $$('#flow .step');
  const flowLog = $('#flow-log');
  let flowTimers = [];
  const logLine = (cls, text) => {
    const d = document.createElement('div'); d.className = cls; d.textContent = text; flowLog.appendChild(d);
    while (flowLog.children.length > 5) flowLog.removeChild(flowLog.firstChild);
  };
  const setStep = (k, state, label) => {
    const el = flowSteps.find((s) => s.dataset.k === k);
    el.classList.remove('live', 'done'); if (state) el.classList.add(state);
    $('.state', el).textContent = label;
  };
  function resetFlow() {
    flowTimers.forEach(clearTimeout); flowTimers = [];
    flowSteps.forEach((s) => { s.classList.remove('live', 'done'); $('.state', s).textContent = 'waiting'; });
    flowLog.innerHTML = '<div class="k">Replay of the recorded ' + D.name + ' run. No AI is called.</div>';
    $('#approve-flow').hidden = true; $('#run-flow').disabled = false; $('#run-flow').textContent = 'Run the pipeline';
  }
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const P = (has3d && pipe) ? pipe : {
    reset() {}, setState() {}, travel: () => sleep(800), activate: () => sleep(900),
    openGate: () => sleep(300), deliver: () => sleep(500), wait: (s) => sleep(s * 1000),
  };
  let flowGen = 0;
  async function flowStep(g, fn) { if (g !== flowGen) throw new Error('stale'); await fn(); if (g !== flowGen) throw new Error('stale'); }
  $('#run-flow').onclick = async () => {
    resetFlow(); P.reset(); const g = ++flowGen; $('#run-flow').disabled = true;
    try {
      setStep('idea', 'live', 'received'); P.setState('idea', 'brief received', 'done');
      logLine('', D.brief);
      await flowStep(g, () => P.wait(0.5));
      await flowStep(g, () => P.travel('plan', 1.3));
      setStep('idea', 'done', 'done'); setStep('plan', 'live', 'planning'); P.setState('plan', 'writing the plan', 'on');
      logLine('k', 'Planning  local ' + D.model + ' · requirements ' + D.reqRange);
      await flowStep(g, () => P.activate('plan'));
      logLine('k', 'Planning  ' + D.design);
      setStep('plan', 'done', 'plan v' + D.version); P.setState('plan', 'plan v' + D.version + ' ready', 'done');
      await flowStep(g, () => P.travel('gate', 1.0));
      setStep('gate', 'live', 'waiting for you'); P.setState('gate', 'waiting for you', 'on');
      logLine('r', 'Gate      ' + D.gateLine);
      $('#approve-flow').hidden = false;
    } catch (_) { /* replaced by a newer run */ }
  };
  $('#approve-flow').onclick = async () => {
    $('#approve-flow').hidden = true; const g = flowGen;
    try {
      setStep('gate', 'done', 'approved'); P.setState('gate', 'approved', 'done');
      logLine('g', 'Gate      requirements + design approved · digest ' + D.digest.slice(0, 8) + '…');
      await flowStep(g, () => P.openGate());
      await flowStep(g, () => P.travel('dev', 1.1));
      setStep('dev', 'live', 'building'); P.setState('dev', 'building', 'on');
      logLine('', 'Develop   contract reviewed · compiling reviewed runtime');
      await flowStep(g, () => P.activate('dev'));
      setStep('dev', 'done', D.files + ' files'); P.setState('dev', D.files + ' source files', 'done');
      logLine('', 'Develop   ' + D.files + ' source files · checkpoint hashed (SHA-256)');
      await flowStep(g, () => P.travel('qa', 1.1));
      setStep('qa', 'live', 'testing'); P.setState('qa', 'testing in Docker', 'on');
      await flowStep(g, () => P.activate('qa'));
      logLine('y', 'Quality   docker · non-root · no network · ' + D.checks);
      setStep('qa', 'done', 'passed'); P.setState('qa', D.checksShort, 'done');
      logLine('', 'Quality   user and developer guides checked against tested files');
      await flowStep(g, () => P.travel('out', 1.0));
      setStep('out', 'live', 'ready');
      await flowStep(g, () => P.deliver());
      setStep('out', 'done', 'delivered'); P.setState('out', 'tested ZIP', 'done');
      logLine('g', 'Done      0 repairs · 0 paid requests · ZIP hashes verified');
      $('#run-flow').disabled = false; $('#run-flow').textContent = 'Run again';
    } catch (_) { /* replaced by a newer run */ }
  };
  hooks[num('#flow')] = () => { flowGen++; resetFlow(); P.reset(); };

  /* ---------- 4: five to three ---------- */
  const merge = $('#merge');
  const setMerge = (three) => {
    merge.classList.toggle('three', three);
    $('#m-three').setAttribute('aria-pressed', String(three));
    $('#m-five').setAttribute('aria-pressed', String(!three));
  };
  $('#m-five').onclick = () => setMerge(false);
  $('#m-three').onclick = () => setMerge(true);
  hooks[num('#merge')] = () => { setMerge(false); setTimeout(() => setMerge(true), 900); };

  /* ---------- 5: traceability ---------- */
  const REQS = D.reqs;
  const reqList = $('#req-list');
  reqList.innerHTML = REQS.map((r, i) => '<button data-i="' + i + '" aria-pressed="false"><span class="id">' + r[0] + '</span><span class="t">' + r[1] + '</span></button>').join('');
  function pickReq(i) {
    const r = REQS[i];
    $$('button', reqList).forEach((b) => b.setAttribute('aria-pressed', String(Number(b.dataset.i) === i)));
    $('#req-id').textContent = r[0] + ' · ' + D.name + ', plan version ' + D.version;
    $('#req-text').textContent = r[1];
    $('#tr-page').textContent = r[2]; $('#tr-beh').textContent = r[3]; $('#tr-fields').textContent = r[4]; $('#tr-tests').innerHTML = r[5].split(', ').map((x) => '<span style="white-space: nowrap">' + x + '</span>').join(', ');
    $('#req-crit').textContent = 'Acceptance criterion: ' + r[6];
    const ch = $('.chain'), rt = $('#req-text');
    [ch, rt].forEach((el) => { el.classList.remove('reveal'); void el.offsetWidth; el.classList.add('reveal'); });
  }
  reqList.addEventListener('click', (e) => { const b = e.target.closest('button'); if (b) pickReq(Number(b.dataset.i)); });
  pickReq(0);

  /* ---------- 6: approval gate ---------- */
  let gateVersion = D.version;
  const DIGEST4 = D.digest;
  function paintGate() {
    const req = $('#g-req').checked, des = $('#g-des').checked;
    $('#c-req').classList.toggle('on', req); $('#c-des').classList.toggle('on', des);
    const open = req && des;
    $('#verdict').classList.toggle('open', open);
    $('#shackle').setAttribute('d', open ? 'M20 28v-8a12 12 0 0 1 24 0' : 'M20 28v-8a12 12 0 0 1 24 0v8');
    $('#v-big').textContent = open ? 'Build unlocked' : 'Build locked';
    $('#v-text').textContent = open
      ? 'Both approvals match version ' + gateVersion + ' and its digest. Development may start.'
      : (req || des ? 'One approval is still missing on version ' + gateVersion + '.' : 'Development cannot start. Both approvals are needed on the current version.');
  }
  $('#g-req').onchange = paintGate; $('#g-des').onchange = paintGate;
  async function digestOf(text) {
    try {
      const buf = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
      return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, '0')).join('');
    } catch (_) { return null; }
  }
  $('#g-edit').onclick = async () => {
    const hadApprovals = $('#g-req').checked || $('#g-des').checked;
    gateVersion += 1;
    $('#g-req').checked = false; $('#g-des').checked = false;
    $('#g-version').textContent = D.name + ' · version ' + gateVersion;
    const d = await digestOf('demo plan edit ' + gateVersion + ' ' + Date.now());
    $('#g-digest').textContent = d ? 'SHA-256 ' + d + '  (new digest, demo)' : 'SHA-256 recomputed for the new version';
    $('#v-audit').textContent = hadApprovals
      ? 'Version ' + (gateVersion - 1) + ' approvals stay in the audit log, but they cannot authorise version ' + gateVersion + '.'
      : 'A changed plan always needs fresh approvals.';
    paintGate();
  };
  $('#g-reset').onclick = () => {
    gateVersion = D.version; $('#g-req').checked = false; $('#g-des').checked = false;
    $('#g-version').textContent = D.name + ' · version ' + D.version;
    $('#g-digest').textContent = 'SHA-256 ' + DIGEST4;
    $('#v-audit').textContent = 'The server refuses an early build with HTTP 409, whatever the browser shows.';
    paintGate();
  };
  hooks[num('#verdict')] = () => { if (gateVersion !== D.version) $('#g-reset').onclick(); };
  paintGate();

  /* ---------- 7: providers ---------- */
  const PROVIDERS = {
    mock: ['Deterministic mock', 'In the test suite', 'Fixed fixtures', 'No AI calls', 'Automated tests and offline demos; always labelled as mock'],
    ollama: ['Local Ollama', 'On our own computer', D.model, 'Separate local attempt ledger', D.providerUse],
    openai: ['OpenAI', 'Cloud API', 'gpt-4.1-mini', 'Paused; call cap 0 until budget is agreed', 'Live experiments within a 200 SAR ceiling'],
    gemini: ['Gemini', 'Cloud API, hosted site', 'gemini-3.5-flash', '150 attempts in total, 20 per account', 'The public Netlify site'],
  };
  const provTabs = $$('.prov-tabs button');
  function pickProv(k) {
    provTabs.forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.p === k)));
    const p = PROVIDERS[k];
    $('#p-name').textContent = p[0]; $('#p-where').textContent = p[1]; $('#p-model').textContent = p[2];
    $('#p-limit').textContent = p[3]; $('#p-use').textContent = p[4];
  }
  provTabs.forEach((b) => { b.onclick = () => pickProv(b.dataset.p); });
  pickProv('ollama');

  /* ---------- 8: quality loop ---------- */
  const SCEN = {
    clean: [[['Development', 'Initial build'], ['Quality', '10 checks in Docker', true]], 'good', 'Passed on the first test. Quality writes both guides. 0 of 2 repairs used.'],
    fixed: [[['Development', 'Initial build'], ['Quality', '1 check failed', false], ['Development', 'Repair 1 from the report'], ['Quality', 'All checks pass', true]], 'good', 'Fixed by repair 1. Guides are written only now.'],
    stuck: [[['Development', 'Initial build'], ['Quality', '2 checks failed', false], ['Development', 'Repair 1'], ['Quality', '1 check failed', false], ['Development', 'Repair 2'], ['Quality', '1 check failed', false]], 'bad', 'Stopped: needs human review. No guides. Rebuilding the same plan cannot reset the limit.'],
  };
  let scen = 'clean', qaTimers = [];
  const scenBtns = $$('#scen button');
  function resetQa() {
    qaTimers.forEach(clearTimeout); qaTimers = [];
    $('#qa-timeline').innerHTML = ''; $('#qa-outcome').className = 'outcome'; $('#qa-outcome').textContent = '';
    $('#pip1').classList.remove('used'); $('#pip2').classList.remove('used'); $('#rep-count').textContent = '0 / 2';
    $('#run-qa').disabled = false;
  }
  scenBtns.forEach((b) => { b.onclick = () => { scen = b.dataset.s; scenBtns.forEach((x) => x.setAttribute('aria-pressed', String(x === b))); resetQa(); }; });
  $('#run-qa').onclick = () => {
    resetQa(); $('#run-qa').disabled = true;
    const [steps, kind, text] = SCEN[scen];
    let repairs = 0;
    steps.forEach(([who, what, ok], i) => {
      qaTimers.push(setTimeout(() => {
        const row = document.createElement('div');
        row.className = 'attempt' + (ok === true ? ' pass' : ok === false ? ' fail' : '');
        row.innerHTML = '<span class="who" style="color: var(' + (who === 'Quality' ? '--qa' : '--dev') + ')">' + who + '</span><span>' + what + '</span><span class="res">' + (ok === true ? 'PASS' : ok === false ? 'FAIL' : '') + '</span>';
        $('#qa-timeline').appendChild(row);
        requestAnimationFrame(() => row.classList.add('show'));
        if (what.startsWith('Repair')) { repairs += 1; $('#pip' + repairs).classList.add('used'); $('#rep-count').textContent = repairs + ' / 2'; }
      }, 200 + i * 650));
    });
    qaTimers.push(setTimeout(() => {
      $('#qa-outcome').className = 'outcome show ' + kind; $('#qa-outcome').textContent = text; $('#run-qa').disabled = false;
    }, 300 + steps.length * 650));
  };
  hooks[num('#scen')] = resetQa;

  /* ---------- 9: sandbox ---------- */
  const BLOCK = {
    net: 'The container has no network interface to the outside. The request fails.',
    ro: 'The source folder is mounted read-only. Tests cannot be rewritten to pass.',
    root: 'It runs as a non-root user with all Linux capabilities dropped and no new privileges.',
    mem: 'Memory and swap are capped at 256 MB. The process is stopped at the limit.',
    pid: 'At most 64 processes and one CPU. A fork bomb hits the ceiling.',
    time: 'After 60 seconds the container is stopped and the run is reported as failed.',
    key: 'Provider keys and other secrets are never mounted or passed to the container.',
    sock: 'The Docker socket is not mounted, so the code cannot start other containers.',
  };
  const tries = $$('#tries button'), ctrls = $$('#controls .control');
  tries.forEach((b) => {
    b.onclick = () => {
      tries.forEach((x) => x.classList.toggle('hit', x === b));
      ctrls.forEach((c) => c.classList.toggle('flash', c.dataset.c === b.dataset.c));
      $('#blocked').innerHTML = '<b>Blocked.</b> ' + BLOCK[b.dataset.c];
      if (sand) sand.attack(b.dataset.c);
    };
  });
  hooks[num('#tries')] = () => { if (sand) sand.reset(); tries.forEach((x) => x.classList.remove('hit')); ctrls.forEach((c) => c.classList.remove('flash')); $('#blocked').textContent = 'Choose an attempt to see which control stops it.'; };

  /* ---------- 10: architecture ---------- */
  const ARCH = {
    browser: ['Browser', 'The workspace is plain HTML, CSS and JavaScript in English or Arabic. It shows the plan, the approvals, the three agent cards, files, Quality results and the preview.'],
    edge: ['Netlify edge', 'Only for the hosted site. Netlify serves HTTPS and forwards each request with a signed header; the server rejects anything that does not come through the edge.'],
    controller: ['FastAPI controller', 'Checks the session, origin and approvals, stores every decision and enforces per-account limits. In accounts mode every route except sign-in needs a session.'],
    worker: ['LangGraph workflow', 'One worker runs Planning, Development and Quality in order: build, test, repair at most twice, then documentation. Exhausted repairs stop for a person.'],
    providers: ['Provider adapters', 'One interface for the mock, local Ollama, OpenAI and Gemini. Timeouts, bounded retries, schema validation and a persistent attempt cap.'],
    preview: ['Preview gateway', 'Generated apps open on port 8002, a different origin. A strict content security policy and origin checks mean the app cannot call the workspace API.'],
    mysql: ['MySQL 8.4', 'Projects, plan versions, approvals, runs, agent outputs, Quality attempts, artifact hashes and provider calls. Alembic migrations, transactions and row locks.'],
    docker: ['Docker sandbox', 'Each test runs in a disposable non-root container with no network and bounded memory, CPU, processes and time. Without Docker the run is blocked.'],
    files: ['Artifact store', 'Every source checkpoint is saved with SHA-256 hashes. The ZIP holds the source, approved plan, Quality report, agent evidence and both guides.'],
  };
  const LINKS = [['browser', 'edge'], ['edge', 'controller'], ['controller', 'worker'], ['worker', 'providers'], ['controller', 'mysql'], ['worker', 'docker'], ['worker', 'files'], ['browser', 'preview'], ['preview', 'docker', 'below']];
  const archNodes = $$('#arch .node');
  function drawArch() {
    const svg = $('#arch-lines');
    const pos = {};
    archNodes.forEach((n) => { pos[n.dataset.n] = { x: n.offsetLeft, y: n.offsetTop, w: n.offsetWidth, h: n.offsetHeight }; });
    if (!pos.browser || !pos.browser.w) return;
    const c = (p) => [p.x + p.w / 2, p.y + p.h / 2];
    const COLORS = ['#5b4ce0', '#0e8f86', '#c2711a'];
    svg.innerHTML = LINKS.map(([a, b, mode], i) => {
      const A = pos[a], B = pos[b];
      let d;
      if (mode === 'below') {
        const y = Math.max(A.y + A.h, B.y + B.h) + 34;
        d = 'M' + c(A)[0] + ' ' + (A.y + A.h) + ' V' + y + ' H' + c(B)[0] + ' V' + (B.y + B.h);
      } else {
        const [x1, y1] = c(A), [x2, y2] = c(B);
        d = 'M' + x1 + ' ' + y1 + ' L' + x2 + ' ' + y2;
      }
      const hot = archSel === a || archSel === b;
      const line = '<path d="' + d + '" fill="none" stroke="' + (hot ? '#141a2e' : '#b9c0d3') + '" stroke-width="' + (hot ? 4 : 3) + '"' + (mode === 'below' ? ' stroke-dasharray="8 8"' : '') + '/>';
      const dur = (1.8 + (i % 3) * 0.35).toFixed(2);
      const color = COLORS[i % 3];
      const dot = (begin, back) => '<circle r="' + (hot ? 9 : 7) + '" fill="' + (back ? '#141a2e' : color) + '" opacity="' + (back ? 0.55 : 1) + '"><animateMotion dur="' + dur + 's" begin="' + begin + 's" repeatCount="indefinite" path="' + d + '"' + (back ? ' keyPoints="1;0" keyTimes="0;1" calcMode="linear"' : '') + '/></circle>';
      return line + dot(-(i * 0.37) % 2, false) + dot(-((i * 0.37) + 0.9) % 2, true);
    }).join('');
  }
  let archSel = 'controller';
  function pickArch(k) {
    archSel = k;
    if (arch3d) arch3d.select(k);
    drawArch();
    archNodes.forEach((n) => n.setAttribute('aria-pressed', String(n.dataset.n === k)));
    $('#arch-detail').innerHTML = '<b>' + ARCH[k][0] + '</b>' + ARCH[k][1];
  }
  archNodes.forEach((n) => { n.onclick = () => pickArch(n.dataset.n); });
  pickArch('controller');
  hooks[num('#arch')] = () => requestAnimationFrame(drawArch);

  /* ---------- 11: state machine ---------- */
  const ORDER = ['planning', 'awaiting', 'queued', 'generating', 'testing', 'documenting', 'completed'];
  let smTimers = [], smAt = -1;
  const stEls = $$('#states .st');
  function paintStates(at) {
    stEls.forEach((el, i) => { el.classList.toggle('on', i === at); el.classList.toggle('done', i < at); });
  }
  function resetSm() {
    smTimers.forEach(clearTimeout); smTimers = []; smAt = -1; paintStates(-1);
    $('#b-review').classList.remove('alert'); $('#sm-msg').textContent = '';
    $('#sm-run').disabled = false; $('#sm-crash').disabled = true;
  }
  $('#sm-run').onclick = () => {
    resetSm(); $('#sm-run').disabled = true; $('#sm-crash').disabled = false;
    ORDER.forEach((_, i) => smTimers.push(setTimeout(() => {
      smAt = i; paintStates(i);
      if (i === ORDER.length - 1) { $('#sm-crash').disabled = true; $('#sm-run').disabled = false; $('#sm-msg').textContent = 'Completed only after tests passed and guides were written.'; }
    }, i * 900)));
  };
  $('#sm-crash').onclick = () => {
    smTimers.forEach(clearTimeout); smTimers = [];
    const was = $$('#states .st')[smAt];
    paintStates(-1); $('#b-review').classList.add('alert');
    $('#sm-msg').textContent = 'Restart during "' + (was ? was.textContent : 'run') + '": marked needs review, checkpoint kept, nothing replayed.';
    $('#sm-crash').disabled = true; $('#sm-run').disabled = false;
  };
  hooks[num('#states')] = resetSm;

  /* ---------- 12: accounts ---------- */
  $('#cross').onclick = () => { $('#u1-denied').hidden = !$('#u1-denied').hidden; $('#u2-denied').hidden = $('#u1-denied').hidden; };
  hooks[num('#cross')] = () => { $('#u1-denied').hidden = true; $('#u2-denied').hidden = true; };

  /* ---------- 13: screenshots ---------- */
  const SHOT_URLS = D.shotUrls;
  const shotBtns = $$('#shot-tabs button'), shotImgs = $$('#shot-view img');
  function pickShot(i) {
    shotBtns.forEach((b) => b.setAttribute('aria-pressed', String(Number(b.dataset.i) === i)));
    const show = i === 4 ? 3 : i;
    shotImgs.forEach((img, n) => img.classList.toggle('on', n === show));
    $('#shot-url').textContent = SHOT_URLS[i];
    const st = $('#shot-stage');
    st.classList.toggle('as-phone', i === 4);
    st.classList.remove('flip'); void st.offsetWidth; st.classList.add('flip');
  }
  shotBtns.forEach((b) => { b.onclick = () => pickShot(Number(b.dataset.i)); });

  /* ---------- 14: acceptance cases ---------- */
  const CASES = D.cases;
  const casesEl = $('#cases');
  casesEl.innerHTML = CASES.map((c) => '<button class="case" aria-expanded="false"><span class="id">' + c[0] + '</span><span>' + c[1] + '</span><span class="tick" aria-label="passed">✓</span><span class="case-detail">' + (D.casePrefix || 'Expected: ') + c[2] + '</span></button>').join('');
  const statEls = $$('.stats b');
  statEls.forEach((b) => { b.dataset.final = b.textContent; });
  const showFinalStats = () => statEls.forEach((b) => { b.textContent = b.dataset.final; });
  hooks[num('#cases')] = () => {
    const t0 = performance.now();
    const tick = (now) => {
      const k = Math.min(1, (now - t0) / 1300), e = 1 - Math.pow(1 - k, 3);
      statEls.forEach((b) => {
        const m = b.dataset.final.match(/^(\d+)(.*)$/);
        if (m) b.textContent = Math.round(Number(m[1]) * e) + m[2];
      });
      if (k < 1 && index === num('#cases') - 1) requestAnimationFrame(tick); else showFinalStats();
    };
    requestAnimationFrame(tick);
  };
  casesEl.addEventListener('click', (e) => {
    const b = e.target.closest('.case'); if (!b) return;
    b.setAttribute('aria-expanded', String(b.getAttribute('aria-expanded') !== 'true'));
  });

  /* ---------- Server-enforced rules (optional slide) ---------- */
  if ($('#rules')) {
    const RULES = D.rules || {};
    const rb = $$('#rules .rule-try');
    let ruleTimers = [];
    const resetRules = () => {
      ruleTimers.forEach(clearTimeout); ruleTimers = [];
      rb.forEach((b) => b.setAttribute('aria-pressed', 'false'));
      $('#rules').className = 'rules';
      $('#rule-msg').textContent = ''; $('#rule-req').textContent = '';
      $$('#rule-shots img').forEach((im) => im.classList.remove('on'));
    };
    rb.forEach((b) => {
      b.onclick = () => {
        resetRules();
        const r = RULES[b.dataset.r];
        b.setAttribute('aria-pressed', 'true');
        $('#rules').classList.add('go');
        ruleTimers.push(setTimeout(() => $('#rules').classList.add('at-server'), 650));
        ruleTimers.push(setTimeout(() => {
          $('#rules').classList.add('refused');
          $('#rule-msg').textContent = r.message;
          $('#rule-req').textContent = r.req;
          const im = $('#rule-shots img[data-r="' + b.dataset.r + '"]'); if (im) im.classList.add('on');
        }, 1450));
      };
    });
    hooks[num('#rules')] = resetRules;
  }

  /* ---------- Print / PDF backup ---------- */
  function preparePrint() {
    slides.forEach((s) => {
      if (s.dataset.stage === 'none' || $('.rail', s)) return;
      const r = document.createElement('div'); r.className = 'rail print-only'; r.innerHTML = railHTML; paintRail(r, s.dataset.stage); s.appendChild(r);
    });
    requestAnimationFrame(drawArch);
    if (has3d) AATScenes.all().forEach((sc) => sc.renderOnce());
    showFinalStats();
  }
  window.addEventListener('beforeprint', preparePrint);
  window.addEventListener('afterprint', () => $$('.print-only').forEach((el) => el.remove()));
  window.__deck = { go, preparePrint, drawArch, count: slides.length };

  setTimeout(() => { $('#help').style.opacity = '0'; }, 8000);
  const start = parseInt(location.hash.slice(1), 10);
  go(Number.isFinite(start) ? start - 1 : 0);
  window.addEventListener('load', drawArch);
  window.addEventListener('hashchange', () => { const n = parseInt(location.hash.slice(1), 10); if (Number.isFinite(n) && n - 1 !== index) go(n - 1); });
})();
