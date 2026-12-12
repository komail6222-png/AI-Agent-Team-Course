// 3D scenes for the defense deck. Bundled into ../vendor/scenes.js (see ../README.md); runs offline.
import * as THREE from 'three';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';

const C = {
  paper: 0xf3f5f9, ink: 0x141a2e, plan: 0x5b4ce0, dev: 0x0e8f86, qa: 0xc2711a,
  gate: 0xc2334d, ok: 0x1f8a4c, line: 0xd8dde9, muted: 0x9aa1b9, red: 0xe0405c,
};
const scenes = [];
const DD = Object.assign({ screenIdle: '0 / 10', screenDone: '10 passed', planLine: 'plan v4 approved', checksShort: '10 / 10 passed' }, window.DECK_DATA || {});

export function webgl() {
  try {
    const c = document.createElement('canvas');
    return !!(window.WebGLRenderingContext && (c.getContext('webgl2') || c.getContext('webgl')));
  } catch (_) { return false; }
}

/* ---------- shared helpers ---------- */
const ease = {
  inOut: (k) => (k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2),
  out: (k) => 1 - Math.pow(1 - k, 3),
  back: (k) => { const c1 = 1.70158, c3 = c1 + 1; return 1 + c3 * Math.pow(k - 1, 3) + c1 * Math.pow(k - 1, 2); },
  linear: (k) => k,
};

function tweens() {
  let list = [];
  return {
    add(dur, fn, e = ease.inOut) { return new Promise((res) => list.push({ t: 0, dur: Math.max(0.001, dur), fn, e, res })); },
    update(dt) {
      for (let i = list.length - 1; i >= 0; i--) {
        const tw = list[i];
        tw.t += dt;
        const k = Math.min(1, tw.t / tw.dur);
        tw.fn(tw.e(k));
        if (k >= 1) { list.splice(i, 1); tw.res(); }
      }
    },
    clear() { list = []; },
  };
}

function stage(container, cameraFactory) {
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
  renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.NeutralToneMapping;
  renderer.domElement.className = 'gl';
  container.appendChild(renderer.domElement);
  const overlay = document.createElement('div');
  overlay.className = 'gl-labels';
  container.appendChild(overlay);
  const scene = new THREE.Scene();
  const camera = cameraFactory();
  let w = 1, h = 1;
  function size() {
    w = container.clientWidth || 1; h = container.clientHeight || 1;
    renderer.setSize(w, h, false);
    renderer.domElement.style.width = '100%'; renderer.domElement.style.height = '100%';
    if (camera.isPerspectiveCamera) { camera.aspect = w / h; }
    camera.userData.fit && camera.userData.fit(w / h);
    camera.updateProjectionMatrix();
  }
  size();
  const labels = [];
  function label(html, anchor, cls = '') {
    const el = document.createElement('div');
    el.className = 'gl-label ' + cls;
    el.innerHTML = html;
    overlay.appendChild(el);
    const item = { el, anchor, v: new THREE.Vector3() };
    labels.push(item);
    return el;
  }
  function placeLabels() {
    for (const l of labels) {
      l.anchor.getWorldPosition ? l.anchor.getWorldPosition(l.v) : l.v.copy(l.anchor);
      l.v.project(camera);
      l.el.style.transform = 'translate(' + ((l.v.x + 1) / 2 * w).toFixed(1) + 'px,' + ((1 - l.v.y) / 2 * h).toFixed(1) + 'px) translate(-50%, -100%)';
    }
  }
  let raf = 0, running = false, last = 0, t = 0;
  const hooks = [];
  const tw = tweens();
  function frame(now) {
    if (!running) return;
    const dt = Math.min(0.05, Math.max(0, (now - last) / 1000));
    last = now; t += dt;
    tw.update(dt);
    hooks.forEach((fn) => fn(dt, t));
    renderer.render(scene, camera);
    placeLabels();
    raf = requestAnimationFrame(frame);
  }
  const api = {
    renderer, scene, camera, overlay, label, tw, onFrame: (fn) => hooks.push(fn), size,
    start() { if (running) return; if ((container.clientWidth || 1) !== w || (container.clientHeight || 1) !== h) size(); running = true; last = performance.now(); raf = requestAnimationFrame(frame); },
    stop() { running = false; cancelAnimationFrame(raf); },
    renderOnce() { if ((container.clientWidth || 1) !== w || (container.clientHeight || 1) !== h) size(); hooks.forEach((fn) => fn(0, t)); renderer.render(scene, camera); placeLabels(); },
    get time() { return t; },
  };
  scenes.push(api);
  return api;
}

function mat(color, o = {}) { return new THREE.MeshStandardMaterial({ color, roughness: 0.55, metalness: 0.05, ...o }); }
function box(w, h, d, m, r = 0.06) {
  const mesh = new THREE.Mesh(r ? new RoundedBoxGeometry(w, h, d, 3, Math.min(r, w / 2, h / 2, d / 2)) : new THREE.BoxGeometry(w, h, d), m);
  mesh.castShadow = true; mesh.receiveShadow = true;
  return mesh;
}
function canvasTex(w, h, draw) {
  const c = document.createElement('canvas');
  c.width = w; c.height = h;
  draw(c.getContext('2d'), w, h);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 8;
  return tex;
}
function roundRect(g, x, y, w, h, r) { g.beginPath(); g.roundRect(x, y, w, h, r); }
const FONT = '"Segoe UI Variable Text", "Segoe UI", system-ui, sans-serif';
const MONO = '"Cascadia Mono", Consolas, monospace';

function glowTexture() {
  return canvasTex(128, 128, (g) => {
    const grad = g.createRadialGradient(64, 64, 0, 64, 64, 64);
    grad.addColorStop(0, 'rgba(255,255,255,0.95)');
    grad.addColorStop(0.35, 'rgba(255,255,255,0.35)');
    grad.addColorStop(1, 'rgba(255,255,255,0)');
    g.fillStyle = grad; g.fillRect(0, 0, 128, 128);
  });
}

function lights(scene, shadowBox = 14) {
  scene.add(new THREE.HemisphereLight(0xffffff, 0xd9deeb, 1.5));
  const sun = new THREE.DirectionalLight(0xffffff, 2.4);
  sun.position.set(7, 16, 10);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  Object.assign(sun.shadow.camera, { left: -shadowBox, right: shadowBox, top: shadowBox, bottom: -shadowBox, near: 1, far: 50 });
  sun.shadow.radius = 5;
  sun.shadow.bias = -0.0004;
  scene.add(sun);
  const fill = new THREE.DirectionalLight(0xdfe3ff, 0.6);
  fill.position.set(-10, 6, -6);
  scene.add(fill);
}

/* ---------- camera rig: optional fly-in and gentle mouse parallax ---------- */
const mouse = { x: 0, y: 0 };
window.addEventListener('pointermove', (e) => {
  mouse.x = (e.clientX / window.innerWidth) * 2 - 1;
  mouse.y = (e.clientY / window.innerHeight) * 2 - 1;
});
const UP = new THREE.Vector3(0, 1, 0);
function cameraRig(S, cam, base, target, { amount = 1, intro = false } = {}) {
  const tg = new THREE.Vector3(...target);
  const rel = new THREE.Vector3(...base).sub(tg);
  const cur = { x: 0, y: 0 };
  let introT = intro ? 0 : 1;
  S.onFrame((dt) => {
    cur.x += (mouse.x - cur.x) * Math.min(1, dt * 2.5);
    cur.y += (mouse.y - cur.y) * Math.min(1, dt * 2.5);
    if (introT < 1) introT = Math.min(1, introT + dt / 2.0);
    const e = ease.inOut(introT);
    const p = rel.clone().applyAxisAngle(UP, (1 - e) * 0.55 + cur.x * 0.07 * amount);
    p.y += (1 - e) * 5 - cur.y * 1.1 * amount;
    cam.position.copy(tg).add(p);
    cam.lookAt(tg);
    if (cam.isOrthographicCamera) { cam.zoom = 0.55 + 0.45 * e; cam.updateProjectionMatrix(); }
  });
  return { replay() { introT = intro ? 0 : 1; } };
}

/* ---------- the three-agent production line ---------- */
export function factory(container, opts = {}) {
  const hero = opts.mode === 'hero';
  const viewWidth = opts.viewWidth || (hero ? 25 : 26.5);
  const S = stage(container, () => {
    const cam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.1, 200);
    const pos = opts.camPos || (hero ? [15, 13.5, 17] : [5.5, 10.5, 19]);
    cam.position.set(pos[0], pos[1], pos[2]);
    cam.lookAt(opts.lookX ?? (hero ? 0.3 : 0.2), opts.lookY ?? (hero ? 0.4 : 1.15), opts.lookZ ?? (hero ? 0 : -0.6));
    cam.userData.fit = (aspect) => {
      const vw = viewWidth, vh = vw / aspect;
      Object.assign(cam, { left: -vw / 2, right: vw / 2, top: vh / 2, bottom: -vh / 2 });
    };
    return cam;
  });
  const { scene, tw } = S;
  lights(scene, 15);
  const rig = cameraRig(S, S.camera, opts.camPos || (hero ? [15, 13.5, 17] : [5.5, 10.5, 19]),
    [opts.lookX ?? (hero ? 0.3 : 0.2), opts.lookY ?? (hero ? 0.4 : 1.15), opts.lookZ ?? (hero ? 0 : -0.6)],
    { amount: hero ? 1 : 0.35, intro: !!opts.intro });

  const X = { idea: -9.3, plan: -5.4, gate: -1.7, dev: 2.2, qa: 6.0, out: 9.3 };
  const COLOR = { idea: 0xffffff, plan: C.plan, gate: C.gate, dev: C.dev, qa: C.qa, out: C.ok };

  // Platform and track
  const platform = box(23.4, 0.7, 7.4, mat(0xe7eaf2, { roughness: 0.8 }), 0.3);
  platform.position.y = -0.35; platform.castShadow = false;
  scene.add(platform);
  const lip = box(23.6, 0.18, 7.6, mat(0xd6dbe8, { roughness: 0.9 }), 0.09);
  lip.position.y = -0.62; lip.castShadow = false;
  scene.add(lip);
  const track = box(20.8, 0.12, 1.2, mat(0xd2d7e4, { roughness: 0.7 }), 0.05);
  track.position.y = 0.06; track.castShadow = false;
  scene.add(track);
  const rail = mat(0xbfc6d8, { roughness: 0.4, metalness: 0.3 });
  [-0.62, 0.62].forEach((z) => { const r = box(20.8, 0.1, 0.06, rail, 0); r.position.set(0, 0.16, z); r.castShadow = false; scene.add(r); });

  // Progress lights along the track
  const dotGeo = new THREE.CylinderGeometry(0.075, 0.075, 0.05, 14);
  const dots = [];
  for (let i = 0; i < 60; i++) {
    const x = -10.2 + i * (20.4 / 59);
    [-0.42, 0.42].forEach((z) => {
      const m = new THREE.Mesh(dotGeo, new THREE.MeshStandardMaterial({ color: 0xc7cddc, emissive: 0x000000, roughness: 0.4 }));
      m.position.set(x, 0.14, z);
      scene.add(m);
      dots.push(m);
    });
  }
  const sectionColor = (x) => (x < X.plan ? 0x8c96b8 : x < X.gate ? C.plan : x < X.dev ? C.gate : x < X.qa ? C.dev : x < X.out ? C.qa : C.ok);

  // Idea: a floating brief on a pedestal
  const idea = new THREE.Group();
  idea.position.set(X.idea, 0, -2.1);
  const ped = new THREE.Mesh(new THREE.CylinderGeometry(0.75, 0.85, 0.55, 40), mat(0xffffff));
  ped.position.y = 0.27; ped.castShadow = ped.receiveShadow = true; idea.add(ped);
  const briefTex = canvasTex(256, 340, (g, w, h) => {
    g.fillStyle = '#ffffff'; g.fillRect(0, 0, w, h);
    g.fillStyle = '#141a2e'; g.font = '700 30px ' + FONT; g.fillText('Brief', 26, 52);
    g.fillStyle = '#c9cfdf';
    [92, 128, 164, 200, 236, 272].forEach((y, i) => { roundRect(g, 26, y, i % 3 === 2 ? 130 : 200, 14, 7); g.fill(); });
  });
  const paper = new THREE.Mesh(new THREE.BoxGeometry(1.0, 1.32, 0.03), [0, 0, 0, 0, new THREE.MeshStandardMaterial({ map: briefTex, roughness: 0.6 }), mat(0xf4f5f9)].map((m) => m || mat(0xf4f5f9)));
  paper.position.y = 1.55; paper.castShadow = true; idea.add(paper);
  scene.add(idea);

  // Planning: requirement and design blueprints floating over the track
  const plan = new THREE.Group();
  plan.position.set(X.plan, 0, 0);
  const planBase = box(2.4, 0.5, 1.4, mat(C.plan, { roughness: 0.45 }), 0.12);
  planBase.position.set(0, 0.25, -2.25); plan.add(planBase);
  const postMat = mat(0x3f33b0, { roughness: 0.4, metalness: 0.2 });
  [-1.05, 1.05].forEach((z) => { const p = box(0.18, 2.9, 0.18, postMat, 0.05); p.position.set(0, 1.45, z * 1.0); plan.add(p); });
  const bpTex = (title, seed) => canvasTex(512, 320, (g, w, h) => {
    g.fillStyle = 'rgba(91,76,224,0.92)'; g.fillRect(0, 0, w, h);
    g.strokeStyle = 'rgba(255,255,255,0.18)'; g.lineWidth = 1;
    for (let x = 0; x < w; x += 32) { g.beginPath(); g.moveTo(x, 0); g.lineTo(x, h); g.stroke(); }
    for (let y = 0; y < h; y += 32) { g.beginPath(); g.moveTo(0, y); g.lineTo(w, y); g.stroke(); }
    g.fillStyle = '#ffffff'; g.font = '700 34px ' + FONT; g.fillText(title, 28, 52);
    g.strokeStyle = 'rgba(255,255,255,0.9)'; g.lineWidth = 3;
    for (let i = 0; i < 4; i++) {
      const y = 86 + i * 54;
      g.fillStyle = 'rgba(255,255,255,0.95)'; g.font = '600 20px ' + MONO; g.fillText('REQ-0' + (i + 1 + seed), 28, y + 22);
      g.fillStyle = 'rgba(255,255,255,0.5)'; roundRect(g, 150, y + 8, 200 + ((i * 53 + seed * 31) % 140), 14, 7); g.fill();
    }
  });
  const panels = [];
  [['Requirements', 0, 1.95], ['Design', 4, 2.45]].forEach(([title, seed, y], i) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(2.6, 0.05, 1.7), [mat(C.plan), mat(C.plan), new THREE.MeshStandardMaterial({ map: bpTex(title, seed), roughness: 0.5, emissive: 0x2a1f9a, emissiveIntensity: 0.15 }), mat(C.plan), mat(C.plan), mat(C.plan)]);
    m.position.set(i ? 0.3 : -0.25, y, 0);
    m.castShadow = true;
    plan.add(m);
    panels.push(m);
  });
  scene.add(plan);

  // Approval gate: arch, lamps and a barrier that lifts when a person approves
  const gate = new THREE.Group();
  gate.position.set(X.gate, 0, 0);
  const gateMat = mat(C.gate, { roughness: 0.4 });
  [-1.05, 1.05].forEach((z) => { const p = box(0.42, 2.5, 0.42, gateMat, 0.1); p.position.set(0, 1.25, z); gate.add(p); });
  const beam = box(0.5, 0.38, 2.6, gateMat, 0.12); beam.position.set(0, 2.55, 0); gate.add(beam);
  const lampMat = new THREE.MeshStandardMaterial({ color: C.red, emissive: C.red, emissiveIntensity: 1.2 });
  const lamps = [-1.05, 1.05].map((z) => { const l = new THREE.Mesh(new THREE.SphereGeometry(0.15, 24, 16), lampMat); l.position.set(0.24, 2.0, z); gate.add(l); return l; });
  const pivot = new THREE.Group(); pivot.position.set(0, 0.85, -0.85); gate.add(pivot);
  const stripes = canvasTex(256, 32, (g, w, h) => { for (let i = 0; i < 8; i++) { g.fillStyle = i % 2 ? '#ffffff' : '#c2334d'; g.fillRect(i * 32, 0, 32, h); } });
  const barrier = new THREE.Mesh(new THREE.BoxGeometry(0.14, 0.14, 1.75), new THREE.MeshStandardMaterial({ map: stripes, roughness: 0.5 }));
  barrier.position.z = 0.88; barrier.castShadow = true; pivot.add(barrier);
  const person = new THREE.Group();
  const personMat = mat(0x2a3150, { roughness: 0.6 });
  const body = new THREE.Mesh(new THREE.CapsuleGeometry(0.22, 0.45, 6, 16), personMat); body.position.y = 0.55; body.castShadow = true; person.add(body);
  const head = new THREE.Mesh(new THREE.SphereGeometry(0.2, 24, 16), personMat); head.position.y = 1.15; head.castShadow = true; person.add(head);
  person.position.set(0.9, 0, -2.0);
  gate.add(person);
  scene.add(gate);

  // Development: a workshop frame and stacked code blocks
  const dev = new THREE.Group();
  dev.position.set(X.dev, 0, 0);
  const frameMat = mat(0x0b6f68, { roughness: 0.35, metalness: 0.2 });
  [[-0.95, -1.0], [0.95, -1.0], [-0.95, 1.0], [0.95, 1.0]].forEach(([x, z]) => { const p = box(0.16, 2.1, 0.16, frameMat, 0.05); p.position.set(x, 1.05, z); dev.add(p); });
  [[0, 2.1, -1.0, 2.06, 0.16, 0.16], [0, 2.1, 1.0, 2.06, 0.16, 0.16], [-0.95, 2.1, 0, 0.16, 0.16, 2.16], [0.95, 2.1, 0, 0.16, 0.16, 2.16]].forEach(([x, y, z, w, h, d]) => { const b = box(w, h, d, frameMat, 0.04); b.position.set(x, y, z); dev.add(b); });
  const devTex = (lines) => canvasTex(128, 128, (g, w, h) => {
    g.fillStyle = '#0e8f86'; g.fillRect(0, 0, w, h);
    g.fillStyle = 'rgba(255,255,255,0.75)';
    lines.forEach((l, i) => { roundRect(g, 18 + (i % 2) * 14, 24 + i * 22, l, 9, 4); g.fill(); });
  });
  const brickMats = [devTex([70, 50, 80, 40]), devTex([50, 76, 36, 64]), devTex([84, 40, 60, 70])].map((m) => new THREE.MeshStandardMaterial({ map: m, roughness: 0.45 }));
  const bricks = [];
  const brickHome = [];
  const layers = [[3, 0], [2, 1], [1, 2]];
  layers.forEach(([n, level]) => {
    for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) {
      const b = box(0.5, 0.5, 0.5, brickMats[(i + j + level) % 3], 0.08);
      const off = (n - 1) / 2;
      const home = new THREE.Vector3((i - off) * 0.56, 0.25 + level * 0.54, -2.35 + (j - off) * 0.56);
      b.position.copy(home);
      dev.add(b); bricks.push(b); brickHome.push(home);
    }
  });
  scene.add(dev);

  // Quality: scanner ring, sweeping laser and a results screen
  const qa = new THREE.Group();
  qa.position.set(X.qa, 0, 0);
  const ringMat = new THREE.MeshStandardMaterial({ color: C.qa, emissive: C.qa, emissiveIntensity: 0.25, roughness: 0.3, metalness: 0.3 });
  const ring = new THREE.Mesh(new THREE.TorusGeometry(1.2, 0.16, 24, 80), ringMat);
  ring.rotation.y = Math.PI / 2; ring.position.y = 1.25; ring.castShadow = true; qa.add(ring);
  [-0.8, 0.8].forEach((z) => { const f = box(0.5, 0.3, 0.3, mat(0x9a5813), 0.06); f.position.set(0, 0.15, z * 1.3); qa.add(f); });
  const laser = new THREE.Mesh(new THREE.CircleGeometry(1.05, 48), new THREE.MeshBasicMaterial({ color: 0xffb547, transparent: true, opacity: 0, side: THREE.DoubleSide, blending: THREE.AdditiveBlending, depthWrite: false }));
  laser.rotation.y = Math.PI / 2; laser.position.y = 1.25; qa.add(laser);
  const screenCanvas = document.createElement('canvas'); screenCanvas.width = 512; screenCanvas.height = 320;
  const screenTex = new THREE.CanvasTexture(screenCanvas); screenTex.colorSpace = THREE.SRGBColorSpace;
  function drawScreen(done) {
    const g = screenCanvas.getContext('2d');
    g.fillStyle = '#151b2f'; g.fillRect(0, 0, 512, 320);
    g.font = '600 30px ' + MONO;
    g.fillStyle = '#8ea0ff'; g.fillText('docker · no network', 30, 60);
    g.fillStyle = '#d5dbee'; g.fillText(done ? '..........  [100%]' : 'waiting for code', 30, 130);
    g.fillStyle = done ? '#7fd9a8' : '#ffc98a'; g.font = '700 40px ' + MONO; g.fillText(done ? DD.screenDone : DD.screenIdle, 30, 210);
    g.fillStyle = '#8a93ad'; g.font = '600 26px ' + MONO; g.fillText(done ? 'guides written · exit 0' : 'Quality idle', 30, 270);
    screenTex.needsUpdate = true;
  }
  drawScreen(false);
  const screen = new THREE.Group();
  const stand = box(0.14, 1.2, 0.14, mat(0x3a4160), 0.04); stand.position.y = 0.6; screen.add(stand);
  const monitor = new THREE.Mesh(new THREE.BoxGeometry(2.2, 1.38, 0.1), [mat(0x2a3150), mat(0x2a3150), mat(0x2a3150), mat(0x2a3150), new THREE.MeshBasicMaterial({ map: screenTex }), mat(0x2a3150)]);
  monitor.position.y = 1.75; monitor.castShadow = true; screen.add(monitor);
  screen.position.set(0.2, 0, -2.3); screen.rotation.y = 0.35;
  qa.add(screen);
  scene.add(qa);

  // Delivered: a crate that receives the tested package
  const out = new THREE.Group();
  out.position.set(X.out, 0, 0);
  const zipTex = canvasTex(256, 256, (g, w, h) => {
    g.fillStyle = '#1f8a4c'; g.fillRect(0, 0, w, h);
    g.strokeStyle = 'rgba(255,255,255,0.35)'; g.lineWidth = 10; g.strokeRect(14, 14, w - 28, h - 28);
    g.fillStyle = '#ffffff'; g.font = '800 70px ' + FONT; g.textAlign = 'center'; g.fillText('ZIP', w / 2, h / 2 + 24);
  });
  const crateMat = new THREE.MeshStandardMaterial({ map: zipTex, roughness: 0.5 });
  const crate = box(1.5, 1.1, 1.5, [mat(C.ok), mat(C.ok), mat(0x17703c), mat(C.ok), crateMat, mat(C.ok)], 0);
  crate.position.y = 0.55; out.add(crate);
  const hinge = new THREE.Group(); hinge.position.set(-0.75, 1.1, 0); out.add(hinge);
  const lid = box(1.56, 0.12, 1.56, mat(0x17703c), 0.04); lid.position.set(0.78, 0.06, 0); hinge.add(lid);
  hinge.rotation.z = 1.9;
  const checkTex = canvasTex(128, 128, (g) => {
    g.fillStyle = '#1f8a4c'; g.beginPath(); g.arc(64, 64, 60, 0, Math.PI * 2); g.fill();
    g.strokeStyle = '#fff'; g.lineWidth = 14; g.lineCap = 'round'; g.lineJoin = 'round';
    g.beginPath(); g.moveTo(36, 66); g.lineTo(56, 86); g.lineTo(94, 44); g.stroke();
  });
  const check = new THREE.Sprite(new THREE.SpriteMaterial({ map: checkTex, transparent: true, depthWrite: false }));
  check.scale.set(0, 0, 0); check.position.set(0, 2.25, 0); out.add(check);
  scene.add(out);

  // The packet that travels through the line
  const packetMat = new THREE.MeshStandardMaterial({ color: 0xffffff, emissive: 0xffffff, emissiveIntensity: 0.3, roughness: 0.2, metalness: 0.1 });
  const packet = box(0.66, 0.66, 0.66, packetMat, 0.14);
  scene.add(packet);
  const glow = new THREE.Sprite(new THREE.SpriteMaterial({ map: glowTexture(), color: 0xffffff, transparent: true, blending: THREE.AdditiveBlending, depthWrite: false, opacity: 0.9 }));
  glow.scale.set(2.6, 2.6, 1); scene.add(glow);

  // Labels
  const anchors = {};
  const names = { idea: 'Idea', plan: 'Planning', gate: 'Approval', dev: 'Development', qa: 'Quality', out: 'Delivered' };
  const heights = { idea: hero ? 2.6 : 2.3, plan: 3.3, gate: 3.2, dev: 2.7, qa: 3.0, out: 2.0 };
  const zOff = { idea: -2.1, plan: 0, gate: 0, dev: 0, qa: 0, out: 0 };
  const labelEls = {};
  Object.keys(X).forEach((k) => {
    const a = new THREE.Object3D(); a.position.set(X[k], heights[k], zOff[k]); scene.add(a); anchors[k] = a;
    labelEls[k] = opts.labels === false ? document.createElement('div')
      : S.label('<b>' + names[k] + '</b>' + (hero ? '' : '<span></span>'), a, 'k-' + k);
  });

  // State
  let px = X.idea, stageKey = 'idea', gen = 0, gateOpen = 0, scanning = 0, delivered = 0;
  const packetColor = new THREE.Color(0xffffff);
  function setPacketColor(hex) {
    const from = packetColor.clone(), to = new THREE.Color(hex);
    tw.add(0.5, (k) => { packetColor.copy(from).lerp(to, k); });
  }
  function reset() {
    gen++; tw.clear();
    px = X.idea; stageKey = 'idea'; gateOpen = 0; scanning = 0; delivered = 0;
    packetColor.set(0xffffff);
    packet.scale.setScalar(1); glow.material.opacity = 0.9;
    hinge.rotation.z = 1.9; check.scale.set(0, 0, 0);
    brickHome.forEach((h, i) => bricks[i].position.copy(h));
    drawScreen(false);
    Object.keys(labelEls).forEach((k) => { setState(k, ''); labelEls[k].classList.remove('on', 'done'); });
  }
  function setState(k, text, kind) {
    const span = labelEls[k].querySelector('span');
    if (span) span.textContent = text || '';
    labelEls[k].classList.toggle('on', kind === 'on');
    labelEls[k].classList.toggle('done', kind === 'done');
  }
  const guard = (g) => { if (g !== gen) throw new Error('reset'); };
  async function travel(k, dur = 1.1) {
    const g = gen, from = px, to = X[k] + (k === 'out' ? -0.0 : 0);
    await tw.add(dur, (e) => { px = from + (to - from) * e; });
    guard(g); stageKey = k;
  }
  async function activate(k) {
    const g = gen;
    setState(k, '', 'on');
    if (k === 'plan') {
      await tw.add(1.2, (e) => { panels.forEach((p, i) => { p.material[2].emissiveIntensity = 0.15 + Math.sin(e * Math.PI) * 0.9; p.position.y = (i ? 2.45 : 1.95) + Math.sin(e * Math.PI) * 0.25; }); });
      guard(g); setPacketColor(C.plan);
    } else if (k === 'dev') {
      bricks.forEach((b) => { b.position.y += 3.2; });
      await Promise.all(bricks.map((b, i) => new Promise((res) => setTimeout(res, i * 55)).then(() => {
        const home = brickHome[i];
        return tw.add(0.45, (e) => { b.position.y = home.y + 3.2 * (1 - e); }, ease.out);
      })));
      guard(g); setPacketColor(C.dev);
    } else if (k === 'qa') {
      scanning = 1;
      await tw.add(1.6, (e) => { laser.position.x = -0.9 + 1.8 * ((e * 3) % 1); });
      guard(g); scanning = 0; drawScreen(true); setPacketColor(C.ok);
    }
  }
  async function openGate() {
    const g = gen;
    lampMat.color.set(C.ok); lampMat.emissive.set(C.ok);
    await tw.add(0.7, (e) => { gateOpen = e; }, ease.back);
    guard(g);
  }
  async function deliver() {
    const g = gen;
    await tw.add(0.5, (e) => { packet.scale.setScalar(1 - 0.6 * e); glow.material.opacity = 0.9 * (1 - e); delivered = e; });
    guard(g);
    await tw.add(0.5, (e) => { hinge.rotation.z = 1.9 * (1 - e); }, ease.out);
    guard(g);
    if (opts.confetti) burst();
    await tw.add(0.45, (e) => { const s = 0.9 * e; check.scale.set(s, s, s); }, ease.back);
  }

  // Celebration confetti for the closing slide
  const CONF = 180;
  let burst = () => {};
  if (opts.confetti) {
    const geo = new THREE.PlaneGeometry(0.16, 0.28);
    const confMesh = new THREE.InstancedMesh(geo, new THREE.MeshStandardMaterial({ side: THREE.DoubleSide, roughness: 0.5 }), CONF);
    const palette = [C.plan, C.dev, C.qa, C.gate, C.ok, 0xffffff].map((c) => new THREE.Color(c));
    const parts = [];
    const dummy = new THREE.Object3D();
    for (let i = 0; i < CONF; i++) {
      confMesh.setColorAt(i, palette[i % palette.length]);
      parts.push({ p: new THREE.Vector3(), v: new THREE.Vector3(), r: new THREE.Euler(), s: new THREE.Vector3(), life: 0 });
      dummy.scale.setScalar(0); dummy.updateMatrix(); confMesh.setMatrixAt(i, dummy.matrix);
    }
    confMesh.frustumCulled = false;
    scene.add(confMesh);
    burst = () => {
      parts.forEach((q) => {
        q.p.set(X.out + (Math.random() - 0.5) * 0.6, 1.4, (Math.random() - 0.5) * 0.6);
        const a = Math.random() * Math.PI * 2, sp = 2 + Math.random() * 4.5;
        q.v.set(Math.cos(a) * sp * 0.7 - 1.2, 6 + Math.random() * 6, Math.sin(a) * sp * 0.7);
        q.r.set(Math.random() * 6, Math.random() * 6, Math.random() * 6);
        q.s.set((Math.random() - 0.5) * 12, (Math.random() - 0.5) * 12, (Math.random() - 0.5) * 12);
        q.life = 2.6 + Math.random() * 1.2;
      });
    };
    S.onFrame((dt) => {
      if (!dt) return;
      parts.forEach((q, i) => {
        if (q.life <= 0) { dummy.scale.setScalar(0); }
        else {
          q.life -= dt;
          q.v.y -= 9 * dt; q.v.multiplyScalar(1 - 0.9 * dt);
          q.p.addScaledVector(q.v, dt);
          if (q.p.y < 0.05) { q.p.y = 0.05; q.v.set(0, 0, 0); q.s.set(0, 0, 0); }
          q.r.x += q.s.x * dt; q.r.y += q.s.y * dt; q.r.z += q.s.z * dt;
          dummy.position.copy(q.p); dummy.rotation.copy(q.r); dummy.scale.setScalar(Math.min(1, q.life * 2));
        }
        dummy.updateMatrix(); confMesh.setMatrixAt(i, dummy.matrix);
      });
      confMesh.instanceMatrix.needsUpdate = true;
    });
  }
  const wait = (sec) => tw.add(sec, () => {});

  // Per-frame animation
  const tmp = new THREE.Color();
  const BLACK = new THREE.Color(0x000000);
  S.onFrame((dt, t) => {
    paper.rotation.y = Math.sin(t * 0.8) * 0.5; paper.position.y = 1.55 + Math.sin(t * 1.6) * 0.08;
    panels.forEach((p, i) => { p.rotation.y = Math.sin(t * 0.5 + i) * 0.06; });
    pivot.rotation.x = -1.35 * gateOpen;
    if (!gateOpen) { lampMat.color.set(C.red); lampMat.emissive.set(C.red); }
    lampMat.emissiveIntensity = 0.9 + Math.sin(t * 4) * 0.35;
    ringMat.emissiveIntensity = scanning ? 1.1 + Math.sin(t * 18) * 0.3 : 0.25;
    laser.material.opacity = scanning ? 0.45 : 0;
    ring.rotation.x = t * (scanning ? 2.5 : 0.2);
    head.position.y = 1.15 + Math.sin(t * 2) * 0.02;
    person.rotation.y = -0.6 + Math.sin(t * 0.7) * 0.15;
    // packet
    const moving = Math.abs(Math.sin(t * 7)) * 0.08;
    let py = 0.55 + moving;
    let pz = 0;
    if (delivered) { py = 0.55 + 0.5 * (1 - delivered); }
    packet.position.set(px, py, pz);
    packet.rotation.y = t * 0.9;
    packetMat.color.copy(packetColor);
    packetMat.emissive.copy(packetColor);
    packetMat.emissiveIntensity = 0.45;
    glow.position.set(px, py, pz);
    glow.material.color.copy(packetColor);
    // track lights
    dots.forEach((d) => {
      const lit = d.position.x <= px;
      tmp.set(lit ? sectionColor(d.position.x) : 0xc7cddc);
      d.material.color.copy(tmp);
      d.material.emissive.copy(lit ? tmp : BLACK);
      d.material.emissiveIntensity = lit ? 0.7 : 0;
    });
  });

  // Hero mode: loop the whole journey
  async function heroLoop() {
    for (;;) {
      try {
        reset();
        const g = gen;
        await wait(0.6); guard(g);
        await travel('plan', 1.3); await activate('plan');
        await travel('gate', 1.1); await wait(0.5); guard(g); await openGate();
        await travel('dev', 1.1); await activate('dev');
        await travel('qa', 1.1); await activate('qa');
        await travel('out', 1.0); await deliver();
        await wait(2.2); guard(g);
      } catch (_) { await new Promise((r) => setTimeout(r, 50)); }
    }
  }
  reset();
  if (hero) heroLoop();
  return Object.assign(S, { reset, travel, activate, openGate, deliver, wait, setState, intro: rig.replay, freeze(k) { px = X[k]; } });
}

/* ---------- the Docker sandbox ---------- */
export function sandbox(container) {
  const S = stage(container, () => {
    const cam = new THREE.PerspectiveCamera(36, 1, 0.1, 100);
    cam.position.set(6.6, 4.9, 8.4);
    cam.lookAt(0, 1.85, 0);
    return cam;
  });
  const { scene, tw } = S;
  lights(scene, 8);
  const world = new THREE.Group(); scene.add(world);

  const floor = new THREE.Mesh(new THREE.CylinderGeometry(4.6, 4.8, 0.3, 64), mat(0xe7eaf2, { roughness: 0.85 }));
  floor.position.y = -0.15; floor.receiveShadow = true; world.add(floor);

  const SIZE = 3.6, HALF = SIZE / 2, CY = HALF + 0.05;
  const glass = new THREE.Mesh(new THREE.BoxGeometry(SIZE, SIZE, SIZE), new THREE.MeshStandardMaterial({ color: 0xb9c6ff, transparent: true, opacity: 0.1, roughness: 0.1, metalness: 0.1, depthWrite: false, side: THREE.DoubleSide }));
  glass.position.y = CY; world.add(glass);
  const edgeMat = new THREE.MeshStandardMaterial({ color: 0x7d88ad, roughness: 0.35, metalness: 0.4, emissive: 0x000000 });
  const edgeGeo = new THREE.CylinderGeometry(0.06, 0.06, SIZE + 0.12, 12);
  const corners = [-HALF, HALF];
  corners.forEach((a) => corners.forEach((b) => {
    const v = new THREE.Mesh(edgeGeo, edgeMat); v.position.set(a, CY, b); v.castShadow = true; world.add(v);
    const hx = new THREE.Mesh(edgeGeo, edgeMat); hx.rotation.z = Math.PI / 2; hx.position.set(0, CY + a, b); hx.castShadow = true; world.add(hx);
    const hz = new THREE.Mesh(edgeGeo, edgeMat); hz.rotation.x = Math.PI / 2; hz.position.set(a, CY + b, 0); hz.castShadow = true; world.add(hz);
  }));
  // Read-only source tray inside the container
  const srcTex = canvasTex(512, 512, (g, w, h) => {
    g.fillStyle = '#eef1f8'; g.fillRect(0, 0, w, h);
    g.fillStyle = '#5d6582'; g.font = '700 44px ' + MONO; g.fillText('app.py', 40, 90); g.fillText('tests/', 40, 160);
    g.fillStyle = '#c2334d'; g.font = '700 40px ' + FONT; g.fillText('read-only', 40, 440);
    g.fillStyle = '#c9cfdf'; [200, 250, 300, 350].forEach((y, i) => { roundRect(g, 40, y, 260 + (i * 47) % 140, 18, 9); g.fill(); });
  });
  const tray = new THREE.Mesh(new THREE.BoxGeometry(2.6, 0.12, 2.6), [mat(0xd6dbe8), mat(0xd6dbe8), new THREE.MeshStandardMaterial({ map: srcTex, roughness: 0.6 }), mat(0xd6dbe8), mat(0xd6dbe8), mat(0xd6dbe8)]);
  tray.position.y = 0.16; tray.receiveShadow = true; world.add(tray);

  // The generated process
  const orbMat = new THREE.MeshStandardMaterial({ color: C.dev, emissive: C.dev, emissiveIntensity: 0.55, roughness: 0.3, flatShading: true });
  const orb = new THREE.Mesh(new THREE.IcosahedronGeometry(0.55, 1), orbMat);
  orb.position.y = CY; orb.castShadow = true; world.add(orb);
  const shell = new THREE.Mesh(new THREE.IcosahedronGeometry(0.72, 1), new THREE.MeshBasicMaterial({ color: 0x7fe0d6, wireframe: true, transparent: true, opacity: 0.45 }));
  shell.position.y = CY; world.add(shell);
  const orbGlow = new THREE.Sprite(new THREE.SpriteMaterial({ map: glowTexture(), color: C.dev, transparent: true, blending: THREE.AdditiveBlending, depthWrite: false, opacity: 0.7 }));
  orbGlow.scale.set(2.6, 2.6, 1); orbGlow.position.y = CY; world.add(orbGlow);
  const limit = new THREE.Mesh(new THREE.IcosahedronGeometry(1.35, 2), new THREE.MeshBasicMaterial({ color: C.red, wireframe: true, transparent: true, opacity: 0 }));
  limit.position.y = CY; world.add(limit);

  // Things outside the container that the code might try to reach
  const props = {};
  const globe = new THREE.Group();
  globe.add(new THREE.Mesh(new THREE.SphereGeometry(0.55, 32, 24), mat(0x9fb0ff, { roughness: 0.5 })));
  globe.add(new THREE.Mesh(new THREE.SphereGeometry(0.58, 12, 8), new THREE.MeshBasicMaterial({ color: C.plan, wireframe: true })));
  globe.position.set(3.6, CY, 0.3); world.add(globe); props.net = globe;
  const key = new THREE.Group();
  const gold = mat(0xd9a33a, { metalness: 0.6, roughness: 0.3 });
  const bow = new THREE.Mesh(new THREE.TorusGeometry(0.28, 0.09, 16, 40), gold); key.add(bow);
  const shaft = box(0.9, 0.12, 0.12, gold, 0.03); shaft.position.x = 0.7; key.add(shaft);
  const bit = box(0.12, 0.28, 0.12, gold, 0.03); bit.position.set(1.0, -0.16, 0); key.add(bit);
  key.position.set(-4.2, CY, 0.4); key.rotation.y = 0.3; world.add(key); props.key = key;
  const sock = new THREE.Group();
  const whale = box(1.3, 0.55, 0.75, mat(0x2496ed, { roughness: 0.4 }), 0.18); sock.add(whale);
  [[-0.35, 0.42], [0, 0.42], [0.35, 0.42], [-0.17, 0.7], [0.17, 0.7]].forEach(([x, y]) => { const c = box(0.3, 0.26, 0.3, mat(0x7cc4f8), 0.04); c.position.set(x, y, 0); sock.add(c); });
  sock.position.set(-0.6, CY - 0.4, -3.7); world.add(sock); props.sock = sock;
  const crown = new THREE.Mesh(new THREE.OctahedronGeometry(0.42), mat(C.gate, { roughness: 0.3, metalness: 0.3 }));
  crown.position.set(0, SIZE + 0.75, 0); crown.castShadow = true; world.add(crown); props.root = crown;

  const labelOf = (txt, obj, dy = 0.9) => { const a = new THREE.Object3D(); a.position.copy(obj.position); a.position.y += dy; world.add(a); S.label('<span>' + txt + '</span>', a, 'small'); };
  labelOf('internet', globe); labelOf('API key', key, 0.7); labelOf('Docker host', sock, 1.2); labelOf('root', crown, 0.55);

  // Effects
  const fx = new THREE.Group(); world.add(fx);
  const redMat = (o = 1) => new THREE.MeshBasicMaterial({ color: C.red, transparent: true, opacity: o, side: THREE.DoubleSide, depthWrite: false });
  let flash = 0;
  function ripple(point, normal) {
    const r = new THREE.Mesh(new THREE.RingGeometry(0.08, 0.16, 48), redMat());
    r.position.copy(point).addScaledVector(normal, -0.01);
    r.lookAt(r.position.clone().add(normal));
    fx.add(r);
    flash = 1;
    tw.add(0.8, (e) => { r.scale.setScalar(1 + e * 9); r.material.opacity = 1 - e; }, ease.out).then(() => { fx.remove(r); r.geometry.dispose(); });
  }
  async function shoot(target, normal) {
    const p = new THREE.Mesh(new THREE.SphereGeometry(0.13, 16, 12), new THREE.MeshStandardMaterial({ color: C.red, emissive: C.red, emissiveIntensity: 1.2, transparent: true }));
    const from = new THREE.Vector3(0, CY, 0);
    p.position.copy(from); fx.add(p);
    await tw.add(0.45, (e) => { p.position.lerpVectors(from, target, e); }, ease.inOut);
    ripple(target, normal);
    const back = target.clone().lerp(from, 0.45);
    await tw.add(0.45, (e) => { p.position.lerpVectors(target, back, e); p.material.opacity = 1 - e; p.scale.setScalar(1 - e); }, ease.out);
    fx.remove(p);
  }
  const FACE = {
    net: [new THREE.Vector3(HALF, CY + 0.2, 0.3), new THREE.Vector3(1, 0, 0)],
    key: [new THREE.Vector3(-HALF, CY + 0.1, 0.4), new THREE.Vector3(-1, 0, 0)],
    sock: [new THREE.Vector3(-0.6, CY - 0.3, -HALF), new THREE.Vector3(0, 0, -1)],
    root: [new THREE.Vector3(0, CY + HALF, 0), new THREE.Vector3(0, 1, 0)],
    ro: [new THREE.Vector3(0.4, 0.23, 0.5), new THREE.Vector3(0, -1, 0)],
  };
  let busy = 0, gen = 0;
  async function attack(kind) {
    const g = ++gen;
    tw.clear(); fx.clear(); limit.material.opacity = 0; orb.scale.setScalar(1); shell.scale.setScalar(1); orbMat.emissiveIntensity = 0.55;
    busy = 1;
    if (FACE[kind]) {
      const [p, n] = FACE[kind];
      await shoot(p, n);
      if (kind === 'ro') { tray.material[2].emissive = new THREE.Color(C.red); await tw.add(0.5, (e) => { tray.material[2].emissiveIntensity = 0.4 * (1 - e); }); }
    } else if (kind === 'mem') {
      limit.material.opacity = 0.5;
      await tw.add(0.9, (e) => { const s = 1 + e * 1.45; orb.scale.setScalar(s); shell.scale.setScalar(s); }, ease.inOut);
      if (g !== gen) return;
      flash = 1; limit.material.opacity = 0.9;
      await tw.add(0.6, (e) => { const s = 2.45 - 1.45 * e; orb.scale.setScalar(s); shell.scale.setScalar(s); limit.material.opacity = 0.9 * (1 - e); }, ease.back);
    } else if (kind === 'pid') {
      const minis = [];
      for (let i = 0; i < 64; i++) {
        const m = new THREE.Mesh(new THREE.SphereGeometry(0.07, 8, 6), new THREE.MeshStandardMaterial({ color: C.dev, emissive: C.dev, emissiveIntensity: 0.6, transparent: true }));
        const dir = new THREE.Vector3(Math.random() - 0.5, Math.random() - 0.5, Math.random() - 0.5).normalize();
        m.userData = { dir, r: 0.7 + Math.random() * 0.9 };
        m.position.set(0, CY, 0); fx.add(m); minis.push(m);
      }
      await tw.add(0.8, (e) => minis.forEach((m) => m.position.set(0, CY, 0).addScaledVector(m.userData.dir, m.userData.r * e)), ease.out);
      if (g !== gen) return;
      flash = 1;
      minis.forEach((m) => { m.material.color.set(C.red); m.material.emissive.set(C.red); });
      await tw.add(0.7, (e) => minis.forEach((m) => { m.material.opacity = 1 - e; }));
      minis.forEach((m) => fx.remove(m));
    } else if (kind === 'time') {
      const ring = new THREE.Mesh(new THREE.TorusGeometry(1.05, 0.04, 8, 80, 0.001), new THREE.MeshBasicMaterial({ color: C.qa }));
      ring.position.y = CY; fx.add(ring);
      await tw.add(1.3, (e) => { ring.geometry.dispose(); ring.geometry = new THREE.TorusGeometry(1.05, 0.04, 8, 80, Math.max(0.001, e * Math.PI * 2)); ring.rotation.y = Math.PI / 2 * 0; });
      if (g !== gen) return;
      flash = 1; ring.material.color.set(C.red);
      await tw.add(0.4, (e) => { orb.scale.setScalar(1 - 0.8 * e); orbMat.emissiveIntensity = 0.55 * (1 - e); });
      fx.remove(ring);
      await tw.add(0.6, (e) => { orb.scale.setScalar(0.2 + 0.8 * e); orbMat.emissiveIntensity = 0.55 * e; }, ease.back);
    }
    busy = 0;
  }

  // Drag to rotate, gentle sway otherwise
  let drag = null, yaw = 0, sway = true;
  container.addEventListener('pointerdown', (e) => { drag = { x: e.clientX, yaw }; sway = false; container.setPointerCapture(e.pointerId); });
  container.addEventListener('pointermove', (e) => { if (drag) yaw = drag.yaw + (e.clientX - drag.x) * 0.008; });
  container.addEventListener('pointerup', () => { drag = null; });

  S.onFrame((dt, t) => {
    world.rotation.y = yaw + (sway ? Math.sin(t * 0.3) * 0.32 : 0);
    orb.rotation.set(t * 0.6, t * 0.9, 0);
    shell.rotation.set(-t * 0.4, t * 0.3, 0);
    if (!busy) { const s = 1 + Math.sin(t * 2.2) * 0.05; orb.scale.setScalar(s); shell.scale.setScalar(s * 1.02); }
    orbGlow.material.opacity = 0.5 + Math.sin(t * 2.2) * 0.15;
    globe.rotation.y = t * 0.5;
    key.rotation.z = Math.sin(t * 1.2) * 0.15;
    crown.rotation.y = t * 0.8; crown.position.y = SIZE + 0.75 + Math.sin(t * 1.5) * 0.1;
    flash = Math.max(0, flash - dt * 1.6);
    edgeMat.color.set(0x7d88ad).lerp(new THREE.Color(C.red), flash);
    edgeMat.emissive.set(C.red).multiplyScalar(flash * 0.8);
    glass.material.color.set(0xb9c6ff).lerp(new THREE.Color(C.red), flash * 0.6);
    glass.material.opacity = 0.1 + flash * 0.12;
  });
  return Object.assign(S, { attack, reset() { gen++; tw.clear(); fx.clear(); busy = 0; orb.scale.setScalar(1); limit.material.opacity = 0; } });
}

/* ---------- the system architecture in 3D ---------- */
export function architecture(container, opts = {}) {
  const viewWidth = opts.viewWidth || 30;
  const S = stage(container, () => {
    const cam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.1, 200);
    cam.userData.fit = (aspect) => {
      const vw = viewWidth, vh = vw / aspect;
      Object.assign(cam, { left: -vw / 2, right: vw / 2, top: vh / 2, bottom: -vh / 2 });
    };
    return cam;
  });
  const { scene } = S;
  lights(scene, 16);
  cameraRig(S, S.camera, [4.5, 12.5, 17.5], [-0.8, 0.6, 2.0], { amount: 0.5 });

  // Ground and zones
  const ground = box(23.5, 0.6, 11.4, mat(0xe7eaf2, { roughness: 0.85 }), 0.3);
  ground.position.set(-0.6, -0.3, 2.2); ground.castShadow = false; scene.add(ground);
  const zoneTex = (txt, bg) => canvasTex(512, 96, (g, w, h) => { g.fillStyle = bg; g.fillRect(0, 0, w, h); g.fillStyle = 'rgba(20,26,46,0.55)'; g.font = '600 40px ' + FONT; g.fillText(txt, 24, 62); });
  const zone = (x, z, w, d, txt, bg) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, 0.08, d), [mat(0xdfe3ee), mat(0xdfe3ee), new THREE.MeshStandardMaterial({ color: bg, roughness: 0.9 }), mat(0xdfe3ee), mat(0xdfe3ee), mat(0xdfe3ee)]);
    m.position.set(x, 0.04, z); m.receiveShadow = true; scene.add(m);
    const tag = new THREE.Mesh(new THREE.PlaneGeometry(w * 0.6, w * 0.6 * 96 / 512), new THREE.MeshBasicMaterial({ map: zoneTex(txt, '#' + new THREE.Color(bg).getHexString()), transparent: true }));
    tag.rotation.x = -Math.PI / 2; tag.position.set(x - w * 0.18, 0.09, z + d / 2 - 0.45); scene.add(tag);
  };
  zone(-7.6, 2.2, 6.6, 10.4, 'Internet', 0xe9f3f3);
  zone(3.1, 2.2, 14.0, 10.4, 'Our server', 0xecebfa);

  // Node builders
  const nodes = {};
  const group = (k, x, z) => { const g = new THREE.Group(); g.position.set(x, 0.08, z); g.userData.key = k; scene.add(g); nodes[k] = { g, base: 0.08, glow: null }; return g; };
  const textPanel = (lines, bg, fg, w = 512, h = 256) => canvasTex(w, h, (g) => {
    g.fillStyle = bg; g.fillRect(0, 0, w, h);
    lines.forEach(([t, size, color, y]) => { g.fillStyle = color || fg; g.font = size + ' ' + (t.startsWith('$') ? MONO : FONT); g.fillText(t.replace(/^\$/, ''), 28, y); });
  });

  // Browser: a laptop
  const br = group('browser', -9.4, 0.4);
  const deck = box(2.3, 0.12, 1.6, mat(0xc9cfdd, { metalness: 0.4, roughness: 0.35 }), 0.05); deck.position.y = 0.06; br.add(deck);
  const lid = new THREE.Group(); lid.position.set(0, 0.12, -0.78); lid.rotation.x = -0.32; br.add(lid);
  const scr = new THREE.Mesh(new THREE.BoxGeometry(2.3, 1.5, 0.07), [mat(0xb6bccb), mat(0xb6bccb), mat(0xb6bccb), mat(0xb6bccb), new THREE.MeshBasicMaterial({ map: textPanel([['AI Agent Team', '700 40px', '#141a2e', 62], ['Planning · Development · Quality', '500 26px', '#5d6582', 112], ['$' + DD.planLine, '600 26px', '#1f8a4c', 170], ['$' + DD.checksShort, '600 26px', '#c2711a', 214]], '#f6f7fb', '#141a2e') }), mat(0xb6bccb)]);
  scr.position.set(0, 0.75, 0); scr.castShadow = true; lid.add(scr);

  // Netlify edge: a hexagonal gateway
  const ed = group('edge', -5.7, 0.4);
  const hex = new THREE.Mesh(new THREE.CylinderGeometry(1.0, 1.1, 0.9, 6), mat(0x1fa99e, { roughness: 0.4 })); hex.position.y = 0.45; hex.castShadow = true; ed.add(hex);
  const hexTop = new THREE.Mesh(new THREE.CylinderGeometry(0.7, 0.7, 0.12, 6), new THREE.MeshStandardMaterial({ color: 0xbff3ee, emissive: 0x1fa99e, emissiveIntensity: 0.5 })); hexTop.position.y = 0.96; ed.add(hexTop);

  // FastAPI controller: a server tower
  const co = group('controller', -1.6, 0.4);
  const tower = new THREE.Mesh(new THREE.BoxGeometry(1.6, 2.2, 1.5), [mat(0x4a3cc9), mat(0x4a3cc9), mat(0x6a5cf0), mat(0x4a3cc9), new THREE.MeshStandardMaterial({ map: textPanel([['FastAPI', '700 64px', '#ffffff', 90], ['$:8000', '600 44px', '#c9c2ff', 160], ['$accounts · approvals', '500 30px', '#c9c2ff', 220]], '#5b4ce0', '#fff', 512, 256), emissive: 0x2a1f9a, emissiveIntensity: 0.15 }), mat(0x4a3cc9)]);
  tower.position.y = 1.1; tower.castShadow = true; co.add(tower);
  const leds = [];
  for (let i = 0; i < 3; i++) { const l = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.08, 0.02), new THREE.MeshStandardMaterial({ color: 0x7fd9a8, emissive: 0x7fd9a8, emissiveIntensity: 1 })); l.position.set(-0.55 + i * 0.18, 2.0, 0.76); co.add(l); leds.push(l); }

  // LangGraph workflow: a machine with a turning gear
  const wk = group('worker', 2.6, 0.4);
  const body = box(1.9, 1.0, 1.6, mat(0x2a3150), 0.12); body.position.y = 0.5; wk.add(body);
  const gear = new THREE.Group(); gear.position.set(0, 1.18, 0); wk.add(gear);
  const gearMat = mat(C.qa, { metalness: 0.5, roughness: 0.35 });
  const hub = new THREE.Mesh(new THREE.CylinderGeometry(0.55, 0.55, 0.22, 32), gearMat); hub.castShadow = true; gear.add(hub);
  for (let i = 0; i < 10; i++) { const t = box(0.22, 0.22, 0.26, gearMat, 0.03); const a = i / 10 * Math.PI * 2; t.position.set(Math.cos(a) * 0.62, 0, Math.sin(a) * 0.62); t.rotation.y = -a; gear.add(t); }
  const axle = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.16, 0.3, 16), mat(0x2a3150)); gear.add(axle);

  // Provider adapters: four model chips
  const pv = group('providers', 7.0, -0.6);
  const plinth = box(2.0, 0.24, 2.0, mat(0xd6dbe8), 0.08); plinth.position.y = 0.12; pv.add(plinth);
  [['mock', 0x8c96b8], ['ollama', C.dev], ['openai', 0x2a3150], ['gemini', C.plan]].forEach(([n, col], i) => {
    const chip = new THREE.Mesh(new THREE.BoxGeometry(0.78, 0.22, 0.78), [mat(col), mat(col), new THREE.MeshStandardMaterial({ map: textPanel([[n, '700 70px', '#ffffff', 150]], '#' + new THREE.Color(col).getHexString(), '#fff', 256, 256) }), mat(col), mat(col), mat(col)]);
    chip.position.set((i % 2 ? 0.45 : -0.45), 0.36 + Math.floor(i / 2) * 0.0, (i < 2 ? -0.45 : 0.45)); chip.castShadow = true; pv.add(chip);
    chip.userData.bob = i;
  });

  // Preview gateway: a shielded portal on its own origin
  const pr = group('preview', -5.7, 4.6);
  const frame = box(1.9, 1.6, 0.3, mat(C.gate, { roughness: 0.4 }), 0.1); frame.position.y = 0.8; pr.add(frame);
  const portal = new THREE.Mesh(new THREE.PlaneGeometry(1.3, 1.1), new THREE.MeshStandardMaterial({ map: textPanel([['$:8002', '700 64px', '#ffffff', 120], ['separate origin', '600 36px', '#ffd9df', 190]], '#e0405c', '#fff', 512, 256), emissive: 0xc2334d, emissiveIntensity: 0.25 }));
  portal.position.set(0, 0.8, 0.16); pr.add(portal);

  // MySQL: a stacked database
  const db = group('mysql', -1.6, 4.6);
  for (let i = 0; i < 3; i++) {
    const disc = new THREE.Mesh(new THREE.CylinderGeometry(0.85, 0.85, 0.42, 48), mat(0x2f6db5, { roughness: 0.35, metalness: 0.2 }));
    disc.position.y = 0.24 + i * 0.5; disc.castShadow = true; db.add(disc);
    const ring = new THREE.Mesh(new THREE.TorusGeometry(0.85, 0.03, 8, 48), new THREE.MeshStandardMaterial({ color: 0x9cc3f2, emissive: 0x9cc3f2, emissiveIntensity: 0.4 }));
    ring.rotation.x = Math.PI / 2; ring.position.y = 0.46 + i * 0.5; db.add(ring);
  }

  // Docker sandbox: a glass cube with the running code inside
  const dk = group('docker', 2.6, 4.6);
  const glass = new THREE.Mesh(new THREE.BoxGeometry(1.7, 1.7, 1.7), new THREE.MeshStandardMaterial({ color: 0xb9c6ff, transparent: true, opacity: 0.16, depthWrite: false, side: THREE.DoubleSide }));
  glass.position.y = 0.88; dk.add(glass);
  const edges = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(1.7, 1.7, 1.7)), new THREE.LineBasicMaterial({ color: 0x5a6489 }));
  edges.position.y = 0.88; dk.add(edges);
  const orb = new THREE.Mesh(new THREE.IcosahedronGeometry(0.38, 1), new THREE.MeshStandardMaterial({ color: C.dev, emissive: C.dev, emissiveIntensity: 0.6, flatShading: true }));
  orb.position.y = 0.88; orb.castShadow = true; dk.add(orb);

  // Artifact store: stacked hashed files and the ZIP
  const fs = group('files', 7.0, 3.8);
  for (let i = 0; i < 3; i++) { const f = box(1.3, 0.16, 1.6, mat(0xffffff), 0.04); f.position.set(-0.3 + i * 0.05, 0.1 + i * 0.18, 0); f.rotation.y = i * 0.08; fs.add(f); }
  const zip = box(0.8, 0.7, 0.8, mat(C.ok), 0.08); zip.position.set(0.75, 0.35, 0.6); fs.add(zip);

  // Connections: pipes with travelling packets
  const LINKS = [['browser', 'edge'], ['edge', 'controller'], ['controller', 'worker'], ['worker', 'providers'],
    ['controller', 'mysql'], ['worker', 'docker'], ['worker', 'files'], ['browser', 'preview'], ['preview', 'docker', 'front']];
  const at = (k) => nodes[k].g.position;
  const pipes = [];
  const pipeMat = () => new THREE.MeshStandardMaterial({ color: 0xbfc6d8, roughness: 0.5, metalness: 0.2 });
  const glowMap = glowTexture();
  LINKS.forEach(([a, b, mode], i) => {
    const A = at(a), B = at(b), y = 0.22;
    const pts = [new THREE.Vector3(A.x, y, A.z)];
    if (mode === 'front') { pts.push(new THREE.Vector3(A.x, y, 6.6), new THREE.Vector3(B.x, y, 6.6)); }
    else if (Math.abs(A.x - B.x) > 0.01 && Math.abs(A.z - B.z) > 0.01) pts.push(new THREE.Vector3(B.x, y, A.z));
    pts.push(new THREE.Vector3(B.x, y, B.z));
    const path = new THREE.CurvePath();
    for (let j = 0; j < pts.length - 1; j++) path.add(new THREE.LineCurve3(pts[j], pts[j + 1]));
    const m = pipeMat();
    const tube = new THREE.Mesh(new THREE.TubeGeometry(path, 60, 0.07, 10, false), m);
    tube.receiveShadow = true; scene.add(tube);
    const colors = [C.plan, C.dev, C.qa];
    const dots = [0, 1].map((n) => {
      const col = n ? C.ink : colors[i % 3];
      const s = new THREE.Mesh(new THREE.SphereGeometry(0.13, 16, 12), new THREE.MeshStandardMaterial({ color: col, emissive: col, emissiveIntensity: n ? 0.2 : 0.8 }));
      const halo = new THREE.Sprite(new THREE.SpriteMaterial({ map: glowMap, color: col, transparent: true, blending: THREE.AdditiveBlending, depthWrite: false, opacity: n ? 0 : 0.7 }));
      halo.scale.set(0.9, 0.9, 1); s.add(halo);
      scene.add(s);
      return { s, back: !!n, off: (i * 0.37 + n * 0.5) % 1 };
    });
    pipes.push({ a, b, path, mat: m, dots, len: path.getLength() });
  });

  // Labels (clickable)
  const NAMES = { browser: 'Browser', edge: 'Netlify edge', controller: 'FastAPI controller', worker: 'LangGraph workflow', providers: 'Provider adapters', preview: 'Preview gateway', mysql: 'MySQL 8.4', docker: 'Docker sandbox', files: 'Artifact store' };
  const TOP = { browser: 2.0, edge: 1.6, controller: 2.8, worker: 1.9, providers: 1.2, preview: 2.2, mysql: 1.9, docker: 2.3, files: 1.3 };
  Object.keys(NAMES).forEach((k) => {
    const a = new THREE.Object3D(); a.position.set(0, TOP[k], 0); nodes[k].g.add(a);
    const el = S.label('<b>' + NAMES[k] + '</b>', a, 'pick');
    el.dataset.k = k;
    el.addEventListener('click', () => opts.onPick && opts.onPick(k));
    nodes[k].label = el;
  });

  // Picking by clicking the 3D objects
  const ray = new THREE.Raycaster(), ndc = new THREE.Vector2();
  S.renderer.domElement.addEventListener('pointerdown', (e) => {
    const r = S.renderer.domElement.getBoundingClientRect();
    ndc.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
    ray.setFromCamera(ndc, S.camera);
    const hit = ray.intersectObjects(Object.values(nodes).map((n) => n.g), true)[0];
    if (!hit) return;
    let o = hit.object; while (o && !o.userData.key) o = o.parent;
    if (o && opts.onPick) opts.onPick(o.userData.key);
  });

  let selected = null;
  const ringGeo = new THREE.RingGeometry(1.25, 1.45, 64);
  const selRing = new THREE.Mesh(ringGeo, new THREE.MeshBasicMaterial({ color: C.plan, transparent: true, opacity: 0.85, side: THREE.DoubleSide }));
  selRing.rotation.x = -Math.PI / 2; selRing.visible = false; scene.add(selRing);
  function select(k) {
    selected = k;
    Object.entries(nodes).forEach(([key, n]) => n.label.classList.toggle('on', key === k));
    selRing.visible = !!k;
  }

  S.onFrame((dt, t) => {
    gear.rotation.y = t * 1.4;
    hexTop.rotation.y = t * 0.6;
    orb.rotation.set(t * 0.7, t, 0); orb.scale.setScalar(1 + Math.sin(t * 2.4) * 0.07);
    leds.forEach((l, i) => { l.material.emissiveIntensity = 0.4 + (Math.sin(t * 6 + i * 2) > 0 ? 1 : 0); });
    pv.children.forEach((c) => { if (c.userData.bob !== undefined) c.position.y = 0.36 + Math.max(0, Math.sin(t * 2 + c.userData.bob * 1.6)) * 0.18; });
    Object.entries(nodes).forEach(([k, n]) => {
      const target = k === selected ? 0.5 : 0.08;
      n.g.position.y += (target - n.g.position.y) * Math.min(1, dt * 8 || 1);
    });
    if (selected) {
      const p = nodes[selected].g.position;
      selRing.position.set(p.x, 0.1, p.z);
      selRing.scale.setScalar(1 + Math.sin(t * 3) * 0.05);
    }
    pipes.forEach((pp) => {
      const hot = selected && (pp.a === selected || pp.b === selected);
      pp.mat.color.set(hot ? C.ink : 0xbfc6d8);
      const speed = (hot ? 0.55 : 0.32) * (4 / Math.max(2, pp.len));
      pp.dots.forEach((d) => {
        let u = (t * speed + d.off) % 1;
        if (d.back) u = 1 - u;
        d.s.position.copy(pp.path.getPointAt(u)); d.s.position.y += 0.12;
        d.s.scale.setScalar(hot ? 1.35 : 1);
      });
    });
  });
  return Object.assign(S, { select });
}

export function all() { return scenes; }
