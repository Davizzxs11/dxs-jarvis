/* "Bom dia, Jarvis" stage.
 *
 * The app drives it through window.dxs (boot, source, start, segment, voice,
 * finish, reply, mute, music). The page answers with console lines that start
 * with "__DXS__" followed by JSON, which BriefingPage turns into actions.
 * Every text from feeds goes in with textContent, never as markup.
 */
"use strict";
(() => {
const $ = (s, r = document) => r.querySelector(s);
const body = document.body, root = document.documentElement;
const send = (action, extra) => console.log("__DXS__" + JSON.stringify({ action, ...extra }));
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const mix = (a, b, t) => a + (b - a) * t;
const comma = (v, p = 2) => Number(v).toFixed(p).replace(".", ",");
const round = v => Math.round(Number(v) || 0);

function el(tag, cls, text, ...kids) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  n.append(...kids.filter(Boolean));
  return n;
}
const NS = "http://www.w3.org/2000/svg";
function svg(tag, attrs = {}, ...kids) {
  const n = document.createElementNS(NS, tag);
  for (const k in attrs) n.setAttribute(k, attrs[k]);
  n.append(...kids);
  return n;
}
/* staggered entrance: marks a node as the i-th thing to come in */
const enter = (n, i) => { n.classList.add("in"); n.style.setProperty("--i", i); return n; };

/* spring easing for the Web Animations API */
const SPRING = (() => {
  const pts = [];
  for (let i = 0; i <= 40; i++) { const t = i / 40; pts.push((1 - Math.exp(-6.2 * t) * Math.cos(8.6 * t)).toFixed(4)); }
  pts[40] = 1;
  return `linear(${pts.join(",")})`;
})();

/* ── icons ─────────────────────────────────────────────────────────── */
const PATHS = {
  close: "M6 6l12 12M18 6L6 18", skip: "M6 5l9 7-9 7zM18.5 5v14", replay: "M19 12a7 7 0 1 1-2.2-5.1M19 4v4h-4",
  sound: "M4 9.5h4l5-4v13l-5-4H4zM16.5 9a4.5 4.5 0 0 1 0 6M19 6.5a8 8 0 0 1 0 11", mute: "M4 9.5h4l5-4v13l-5-4H4zM17 9.5l5 5M22 9.5l-5 5",
  mic: "M12 3.5a3 3 0 0 1 3 3v5a3 3 0 0 1-6 0v-5a3 3 0 0 1 3-3zM6 11.5a6 6 0 0 0 12 0M12 17.5v3.5",
  play: "M7 5l12 7-12 7z", pause: "M8 5v14M16 5v14",
  greet: "M5 6.5h14v13H5zM5 10.5h14M9 4v4M15 4v4", week: "M5 19v-6M10 19V8M15 19v-9M20 19V5", agenda: "M5 5h14v14H5zM8.5 12.5l2.5 2.5 4.5-6",
  money: "M4 17l5-6 4 3 7-8M15 6h5v5", news: "M4 6h13v13H6a2 2 0 0 1-2-2zM17 10h3v7a2 2 0 0 1-2 2M7 10h7M7 14h7",
  games: "M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16zM12 8.5l3.5 2.5-1.3 4h-4.4l-1.3-4z", pc: "M4 5h16v11H4zM9 20h6M12 16v4",
  music: "M9 17.5V6l10-2v11.5M9 17.5a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0zM19 15.5a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0z",
  clear: "M12 7.5a4.5 4.5 0 1 0 0 9 4.5 4.5 0 0 0 0-9zM12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M18.7 5.3l-1.4 1.4M6.7 17.3l-1.4 1.4",
  cloudy: "M7 18.5a4 4 0 0 1-.4-8 5.5 5.5 0 0 1 10.6-1A4.5 4.5 0 0 1 17 18.5z",
  rain: "M7 14.5a4 4 0 0 1-.4-8 5.5 5.5 0 0 1 10.6-1A4.5 4.5 0 0 1 17 14.5zM8.5 17.5l-1 3M12.5 17.5l-1 3M16.5 17.5l-1 3",
  storm: "M7 13.5a4 4 0 0 1-.4-8 5.5 5.5 0 0 1 10.6-1A4.5 4.5 0 0 1 17 13.5zM13 12l-3 5h4l-2.5 5",
  snow: "M7 14.5a4 4 0 0 1-.4-8 5.5 5.5 0 0 1 10.6-1A4.5 4.5 0 0 1 17 14.5zM8 18.5v.01M12 20v.01M16 18.5v.01", fog: "M5 8h14M3 12h16M6 16h15",
};
const SOLID = new Set(["play", "skip"]);
const icon = name => svg("svg", { viewBox: "0 0 24 24", fill: SOLID.has(name) ? "currentColor" : "none", stroke: "currentColor",
  "stroke-width": 1.9, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" }, svg("path", { d: PATHS[name] || PATHS.greet }));

/* ── state ─────────────────────────────────────────────────────────── */
const S = {
  phase: "boot", accent: "#8b5cf6", tint: "#8b5cf6", total: 1, index: -1, focus: null, focusKind: "", chips: [], seen: new Set(),
  levels: [], levelsAt: 0, level: 0, estimate: 0, muted: false, segments: [], timers: new Set(), lite: false,
};
const later = (fn, ms) => { const id = setTimeout(() => { S.timers.delete(id); fn(); }, ms); S.timers.add(id); return id; };

/* ── sound (all synthesised, quiet) ────────────────────────────────── */
let ac = null, out = null;
function audio() {
  if (!ac) {
    ac = new AudioContext(); out = ac.createGain(); out.gain.value = .16; out.connect(ac.destination);
  }
  return ac;
}
function tone(freq, at = 0, len = .25, vol = .5, type = "sine", to = freq) {
  if (S.muted) return;
  try {
    const c = audio(), o = c.createOscillator(), g = c.createGain(), t = c.currentTime + at;
    o.type = type; o.frequency.setValueAtTime(freq, t); o.frequency.exponentialRampToValueAtTime(to, t + len);
    g.gain.setValueAtTime(0, t); g.gain.linearRampToValueAtTime(vol, t + .012); g.gain.exponentialRampToValueAtTime(.0008, t + len);
    o.connect(g).connect(out); o.start(t); o.stop(t + len + .05);
  } catch (_) { /* no audio device */ }
}
function whoosh(len = .7, from = 300, to = 2600, vol = .5) {
  if (S.muted) return;
  try {
    const c = audio(), n = c.createBufferSource(), buf = c.createBuffer(1, c.sampleRate * len, c.sampleRate), d = buf.getChannelData(0);
    for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
    const f = c.createBiquadFilter(), g = c.createGain(), t = c.currentTime;
    f.type = "bandpass"; f.Q.value = 1.1; f.frequency.setValueAtTime(from, t); f.frequency.exponentialRampToValueAtTime(to, t + len);
    g.gain.setValueAtTime(0, t); g.gain.linearRampToValueAtTime(vol, t + len * .45); g.gain.linearRampToValueAtTime(0, t + len);
    n.buffer = buf; n.connect(f).connect(g).connect(out); n.start();
  } catch (_) { /* no audio device */ }
}

/* ── the sphere: points on the GPU ─────────────────────────────────── */
const orb = { x: .5, y: .5, r: .27, tx: .5, ty: .5, tr: .27, made: 0, colour: [.55, .36, .96] };
const canvas = $("#gl");
const COUNT = 5600, RING = 1200, DUST = 260;
const VERT = `
attribute vec4 p; attribute float k;
uniform vec2 res, at; uniform float t, r, level, made, dpr; uniform float wave[32];
varying float a; varying float w;
mat3 ry(float x){float c=cos(x),s=sin(x);return mat3(c,0.,-s,0.,1.,0.,s,0.,c);}
mat3 rx(float x){float c=cos(x),s=sin(x);return mat3(1.,0.,0.,0.,c,s,0.,-s,c);}
float wob(vec3 q){return sin(q.x*3.1+t*1.1)*sin(q.y*2.7-t*.8)+sin(q.z*4.3+t*1.5)*.5*sin(q.x*2.3-t);}
void main(){
  vec3 q; float size; a=1.; w=0.;
  if(k<.5){
    float n=wob(p.xyz);
    float lift=1.+n*(.03+level*.13)+level*.05;
    q=p.xyz*lift; w=smoothstep(.35,1.2,n)*(.35+level);
    float e=clamp(made*1.7-p.w*.7,0.,1.); e=1.-pow(1.-e,4.);
    q=mix(p.xyz*(5.+p.w*7.)+vec3(sin(p.w*40.)*2.,cos(p.w*31.)*2.,0.),q,e); a=e;
    q=rx(.32)*ry(t*.22)*q; size=2.7+level*1.5;
  } else if(k<1.5){
    float ang=p.x+t*(.18+p.z*.1); int i=int(mod(p.x/6.2832*32.,32.)); float v=0.;
    for(int j=0;j<32;j++){ if(j==i) v=wave[j]; }
    float rad=1.24+p.y*.03+v*.22*(p.z<.5?1.:0.)+p.z*.17;
    q=vec3(cos(ang)*rad,p.y*.015,sin(ang)*rad);
    q=(p.z<.5?rx(.35):(p.z<1.5?rx(1.15):rx(-.75)))*q;
    float run=fract(p.x/6.2832-t*(.09+p.z*.05)); a=(.12+.88*pow(run,7.))*smoothstep(.55,1.,made); w=pow(run,16.); size=2.4;
  } else {
    vec2 s=vec2(fract(p.x+t*.004*(1.+p.w)),fract(p.y-t*.007*(1.+p.w)))*2.-1.;
    gl_Position=vec4(s,0.,1.); a=(.12+.3*abs(sin(t*.7+p.w*30.)))*made; gl_PointSize=(1.2+p.w*2.)*dpr; return;
  }
  float z=q.z; float f=2.9/(2.9-z);
  a*=mix(.2,1.25,smoothstep(-1.1,1.1,z));
  vec2 px=at*res+q.xy*vec2(1.,-1.)*f*r*res.y;
  gl_Position=vec4(px/res*vec2(2.,-2.)+vec2(-1.,1.),0.,1.);
  gl_PointSize=max(1.,size*f*dpr*clamp(r*res.y/dpr/230.,.45,1.5));
}`;
const FRAG = `
precision mediump float; varying float a; varying float w; uniform vec3 col;
void main(){ float d=length(gl_PointCoord-.5); float s=smoothstep(.5,.12,d); vec3 c=mix(col,vec3(1.),clamp(w,0.,.85)); gl_FragColor=vec4(c*s*a,s*a); }`;
let gl = null, U = {}, flat = null, cloud = null;

function buildCloud() {
  const d = new Float32Array((COUNT + RING + DUST) * 5); let o = 0;
  const put = (...v) => { d.set(v, o); o += 5; };
  /* golden-angle sphere, shuffled so a shorter draw still covers all of it */
  const order = [...Array(COUNT).keys()]; for (let i = COUNT - 1; i; i--) { const j = Math.random() * (i + 1) | 0; [order[i], order[j]] = [order[j], order[i]]; }
  for (const i of order) { const y = 1 - 2 * (i + .5) / COUNT, s = Math.sqrt(1 - y * y), th = i * 2.39996323; put(Math.cos(th) * s, y, Math.sin(th) * s, Math.random(), 0); }
  for (let i = 0; i < RING; i++) put(Math.random() * 6.2832, Math.random() * 2 - 1, i % 3, 0, 1);
  for (let i = 0; i < DUST; i++) put(Math.random(), Math.random(), 0, Math.random(), 2);
  return d;
}
function setupGL() {
  cloud = buildCloud();
  gl = canvas.getContext("webgl", { alpha: true, premultipliedAlpha: true, antialias: false, powerPreference: "high-performance" });
  if (!gl) { flat = canvas.getContext("2d"); return; }
  const make = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); return s; };
  const prog = gl.createProgram();
  gl.attachShader(prog, make(gl.VERTEX_SHADER, VERT)); gl.attachShader(prog, make(gl.FRAGMENT_SHADER, FRAG)); gl.linkProgram(prog);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) { send("log", { text: "shader: " + gl.getProgramInfoLog(prog) }); return; }
  gl.useProgram(prog); gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, cloud, gl.STATIC_DRAW);
  const p = gl.getAttribLocation(prog, "p"), k = gl.getAttribLocation(prog, "k");
  gl.enableVertexAttribArray(p); gl.vertexAttribPointer(p, 4, gl.FLOAT, false, 20, 0);
  gl.enableVertexAttribArray(k); gl.vertexAttribPointer(k, 1, gl.FLOAT, false, 20, 16);
  gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE);
  for (const n of ["res", "at", "t", "r", "level", "made", "dpr", "wave", "col"]) U[n] = gl.getUniformLocation(prog, n);
}
let dpr = 1;
function resize() {
  dpr = Math.min(S.lite ? 1 : 1.5, devicePixelRatio || 1);
  canvas.width = innerWidth * dpr; canvas.height = innerHeight * dpr;
  if (gl) gl.viewport(0, 0, canvas.width, canvas.height);
  place();
}
const history = new Float32Array(32); let histAt = 0;
function drawOrb(t) {
  if (t - histAt > .045) { history.copyWithin(1, 0); history[0] = S.level; histAt = t; }
  if (gl) {
    gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
    gl.uniform2f(U.res, canvas.width, canvas.height); gl.uniform2f(U.at, orb.x, orb.y); gl.uniform1f(U.t, t); gl.uniform1f(U.r, orb.r);
    gl.uniform1f(U.level, S.level); gl.uniform1f(U.made, orb.made); gl.uniform1f(U.dpr, dpr); gl.uniform1fv(U.wave, history);
    gl.uniform3fv(U.col, orb.colour);
    gl.drawArrays(gl.POINTS, 0, S.lite ? COUNT / 2 : COUNT); gl.drawArrays(gl.POINTS, COUNT, RING + DUST);
  } else if (flat) {
    const w = canvas.width, h = canvas.height, R = orb.r * h * orb.made; flat.clearRect(0, 0, w, h);
    flat.fillStyle = `rgb(${orb.colour.map(c => c * 255 | 0)})`;
    const c = Math.cos(t * .22), s = Math.sin(t * .22);
    for (let i = 0; i < 700; i++) { const x = cloud[i * 5], y = cloud[i * 5 + 1], z = cloud[i * 5 + 2], zz = z * c - x * s;
      flat.globalAlpha = .2 + .4 * (zz + 1); flat.fillRect(orb.x * w + (x * c + z * s) * R, orb.y * h + y * R, 2, 2); }
  }
}
const rgb = hex => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255);

/* where the sphere rests in each phase */
function place() {
  const wide = innerWidth / innerHeight;
  if (S.phase === "boot") Object.assign(orb, { tx: .5, ty: .48, tr: .3 });
  else if (S.phase === "done") Object.assign(orb, { tx: .5, ty: 1 - .076, tr: .043 });
  else Object.assign(orb, { tx: .232, ty: .45, tr: clamp(.205 * Math.min(1, wide / 1.7), .11, .205) });
}

/* ── colours ───────────────────────────────────────────────────────── */
const SKY = { clear: "#ffb224", cloudy: "#a9bddf", fog: "#b8bfd6", rain: "#4aa8ff", storm: "#8f7bff", snow: "#cfe8ff" };
function tintOf(kind, d) {
  if (kind === "weather") return d.is_day === false && d.scene === "clear" ? "#7c93ff" : SKY[d.scene] || SKY.clear;
  return { week: "#5ab0ff", money: "#2dd4a0", news: "#ff5c8a", headlines: "#ff5c8a", games: "#8be04e", pc: "#38bdf8", music: d.colour || "#c084fc" }[kind] || S.accent;
}

/* ── animated sky ──────────────────────────────────────────────────── */
const skies = new Set();
function sky(d) {
  const c = el("canvas", "fill"), x = c.getContext("2d"), day = d.is_day !== false, sc = d.scene || "clear";
  const R = n => Array.from({ length: n }, () => [Math.random(), Math.random(), Math.random()]);
  const puffs = R(sc === "clear" ? 3 : 7), drops = R(sc === "storm" ? 190 : 130), stars = R(90), flakes = R(90);
  const grad = !day ? ["#0a1030", "#1c1f54", "#3b2a66"] : { clear: ["#125cbd", "#3b8ce6", "#8fc7f5"], cloudy: ["#4b617f", "#7d92ad", "#b7b9c2"],
    fog: ["#5d6675", "#8b93a0", "#b9bcc2"], rain: ["#1b2a40", "#34506e", "#5c7690"], storm: ["#120f26", "#2c2748", "#4d4566"], snow: ["#64799a", "#9db2cf", "#e3ebf5"] }[sc];
  /* one soft cloud drawn once, reused for every puff */
  const cloudPic = document.createElement("canvas"); cloudPic.width = 420; cloudPic.height = 200; const q = cloudPic.getContext("2d");
  for (const [px, py, pr] of [[120, 125, 62], [185, 88, 78], [265, 105, 70], [320, 132, 52], [215, 135, 70]]) {
    const g = q.createRadialGradient(px, py, 0, px, py, pr), base = day ? (sc === "clear" ? "255,255,255" : sc === "storm" ? "96,90,128" : "214,222,235") : "120,125,175";
    g.addColorStop(0, `rgba(${base},.75)`); g.addColorStop(.55, `rgba(${base},.35)`); g.addColorStop(1, `rgba(${base},0)`); q.fillStyle = g; q.fillRect(0, 0, 420, 200);
  }
  let last = 0, flash = 0;
  const item = { node: c, draw(t) {
    if (t - last < (S.lite ? .05 : .015)) return; const dt = Math.min(.1, t - last); last = t;
    const w = c.width = Math.max(2, c.clientWidth), h = c.height = Math.max(2, c.clientHeight);
    const g = x.createLinearGradient(0, 0, 0, h); grad.forEach((k, i) => g.addColorStop(i / 2, k)); x.fillStyle = g; x.fillRect(0, 0, w, h);
    if (!day) for (const [a, b, s] of stars) { x.globalAlpha = .25 + .7 * Math.abs(Math.sin(t * (.4 + s) + a * 20)); x.fillStyle = "#fff"; x.fillRect(a * w, b * h * .75, 1 + s * 1.6, 1 + s * 1.6); }
    x.globalAlpha = 1;
    if (sc === "clear" || sc === "cloudy") {
      const cx = w * .55, cy = h * .25, r = h * .13;
      if (day) {
        x.save(); x.translate(cx, cy); x.rotate(t * .05); x.globalCompositeOperation = "lighter";
        for (let i = 0; i < 12; i++) { x.rotate(Math.PI / 6); const L = r * (3.4 + Math.sin(t * .9 + i * 1.7)), rg = x.createLinearGradient(0, 0, L, 0);
          rg.addColorStop(.2, "rgba(255,220,140,.3)"); rg.addColorStop(1, "rgba(255,200,90,0)"); x.fillStyle = rg; x.beginPath(); x.moveTo(0, 0); x.lineTo(L, -L * .1); x.lineTo(L, L * .1); x.fill(); }
        x.restore();
      }
      const halo = x.createRadialGradient(cx, cy, 0, cx, cy, r * 3.4);
      halo.addColorStop(0, day ? "rgba(255,240,195,1)" : "rgba(236,240,255,1)"); halo.addColorStop(.27, day ? "rgba(255,222,130,.95)" : "rgba(220,228,255,.95)");
      halo.addColorStop(.31, day ? "rgba(255,200,90,.45)" : "rgba(170,185,255,.28)"); halo.addColorStop(1, "rgba(255,190,80,0)"); x.fillStyle = halo; x.fillRect(0, 0, w, h);
    }
    if (sc !== "fog") puffs.forEach(([a, b, s], i) => { const cw = w * (.42 + s * .4), px = ((a + t * (.006 + s * .009)) % 1.5 - .4) * w; x.globalAlpha = .55 + s * .45; x.drawImage(cloudPic, px, h * (-.08 + b * .38), cw, cw * .48); });
    x.globalAlpha = 1;
    if (sc === "rain" || sc === "storm") { x.strokeStyle = "rgba(200,225,255,.42)"; x.lineWidth = 1.3; x.beginPath();
      for (const [a, b, s] of drops) { const sp = 1.1 + s * .9, yy = (b + t * sp) % 1.15, L = h * (.045 + s * .05), X = ((a + yy * .1) % 1) * w; x.moveTo(X, yy * h - L); x.lineTo(X - L * .16, yy * h); } x.stroke(); }
    if (sc === "snow") { x.fillStyle = "#fff"; for (const [a, b, s] of flakes) { x.globalAlpha = .5 + s * .5; x.beginPath(); x.arc(((a + Math.sin(t * .6 + b * 9) * .02) % 1) * w, ((b + t * (.05 + s * .06)) % 1.05) * h, 1.2 + s * 2.6, 0, 7); x.fill(); } x.globalAlpha = 1; }
    if (sc === "storm") { if (Math.random() < dt * .35) flash = 1; if (flash > .02) { x.fillStyle = `rgba(225,215,255,${flash * .65})`; x.fillRect(0, 0, w, h); flash *= Math.exp(-dt * 9); } }
    if (sc === "fog") for (let i = 0; i < 6; i++) { const y = h * (.12 + i * .15), g2 = x.createLinearGradient(0, y, 0, y + h * .2), o = .13 + .09 * Math.sin(t * .4 + i);
      g2.addColorStop(0, "rgba(255,255,255,0)"); g2.addColorStop(.5, `rgba(255,255,255,${o})`); g2.addColorStop(1, "rgba(255,255,255,0)"); x.fillStyle = g2; x.fillRect(0, y, w, h * .2); }
  } };
  skies.add(item); return c;
}

/* ── chart helpers ─────────────────────────────────────────────────── */
function smooth(pts) {
  let d = `M${pts[0][0]},${pts[0][1]}`;
  for (let i = 1; i < pts.length; i++) { const [a, b] = pts[i - 1], [c, e] = pts[i], m = (a + c) / 2; d += ` C${m.toFixed(2)},${b} ${m.toFixed(2)},${e} ${c},${e}`; }
  return d;
}
let ids = 0;
function area(values, { w = 1000, h = 300, top = 20, bottom = 20, colour = "currentColor", stroke = 5, dot = false }) {
  const lo = Math.min(...values), hi = Math.max(...values), span = hi - lo || 1, id = "g" + ++ids;
  const pts = values.map((v, i) => [+(i / (values.length - 1) * w).toFixed(1), +(top + (1 - (v - lo) / span) * (h - top - bottom)).toFixed(1)]);
  const line = smooth(pts), s = svg("svg", { viewBox: `0 0 ${w} ${h}`, preserveAspectRatio: "none", class: "fill" });
  s.append(svg("defs", {}, svg("linearGradient", { id, x1: 0, y1: 0, x2: 0, y2: 1 }, svg("stop", { offset: 0, "stop-color": colour, "stop-opacity": .5 }), svg("stop", { offset: 1, "stop-color": colour, "stop-opacity": 0 }))));
  const fill = svg("path", { d: `${line} L${w},${h} L0,${h}Z`, fill: `url(#${id})` }); fill.style.animation = "appear 1.2s 1s both";
  s.append(fill, svg("path", { d: line, fill: "none", stroke: colour, "stroke-width": stroke, "stroke-linecap": "round", pathLength: 1, class: "draw", "vector-effect": "non-scaling-stroke" }));
  s.points = pts; return s;
}
function count(node, to, format, ms = 1300) {
  const t0 = performance.now(); node.textContent = format(0);
  const step = now => { const k = clamp((now - t0 - 250) / ms, 0, 1), e = 1 - Math.pow(1 - k, 4); node.textContent = format(to * e); if (k < 1 && node.isConnected) requestAnimationFrame(step); else node.textContent = format(to); };
  requestAnimationFrame(step); return node;
}

/* ── the cards ─────────────────────────────────────────────────────── */
const CARDS = {
  greet(d, pad) {
    const m = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"].indexOf(d.month);
    pad.append(el("div", "row", null, enter(el("div", "big", d.day), 0), el("div", "", null, enter(el("h2", "", d.weekday), 1), enter(el("h3", "", `${d.month} de ${d.year}`), 2),
      d.mark ? enter(el("div", "mark", d.mark), 4) : null)));
    const year = el("div", "year"); for (let i = 0; i < 12; i++) { const b = el("i"); b.style.setProperty("--w", i < m ? "100%" : i === m ? `${d.day / 31 * 100}%` : "0%"); b.style.setProperty("--i", i); year.append(b); }
    pad.append(year, enter(el("div", "name", `${round(d.progress * 100)}% de ${d.year} já foi`), 6)); pad.lastChild.style.marginTop = "2cqh";
  },
  weather(d, pad, card, board) {
    card.prepend(sky(d));
    pad.append(enter(el("div", "name", d.city || "Clima agora"), 0));
    const big = el("div", "big"); count(big, d.temp, v => `${round(v)}°`);
    const desc = enter(el("div", "desc", (d.desc || "").replace(/^./, c => c.toUpperCase())), 2);
    if (d.max != null) desc.append(el("small", "", `${round(d.min)}° a ${round(d.max)}°`));
    const facts = enter(el("dl", "facts"), 3);
    for (const [k, v] of [["Sensação", d.feels != null && `${round(d.feels)}°`], ["Umidade", d.humidity != null && `${round(d.humidity)}%`], ["Vento", d.wind != null && `${round(d.wind)} km/h`],
      ["Índice UV", d.uv != null && round(d.uv)], ["Pôr do sol", d.sunset]]) if (v || v === 0) facts.append(el("dt", "", k), el("dd", "", v));
    pad.append(el("div", "top", null, enter(big, 1), facts), desc);
    if (board && (d.days || []).length) {
      const strip = enter(el("div", "strip"), 4);
      for (const k of d.days) strip.append(el("div", "", null, el("span", "", k.name.slice(0, 3)), icon(k.scene), el("b", "", `${round(k.max)}°`), el("small", "", `${round(k.min)}°`)));
      pad.append(strip); return;
    }
    const hours = d.hours || []; if (hours.length < 4) return;
    const box = enter(el("div", "hours"), 4), chart = area(hours.map(h => h.temp), { colour: "#fff", h: 300, top: 95, bottom: 90, stroke: 3 }); box.append(chart);
    hours.forEach((h, i) => { if (i % 2) return; const left = `${2 + i / (hours.length - 1) * 96}%`, v = el("span", "v", `${round(h.temp)}°`), k = el("span", "h", `${h.hour}h${h.rain >= 40 ? `  ${round(h.rain)}%` : ""}`);
      v.style.left = k.style.left = left; v.style.top = `calc(${chart.points[i][1] / 3}% - 1.75em)`; if (h.rain >= 40) { k.style.color = "#a9d6ff"; k.style.opacity = 1; } box.append(v, k); });
    pad.append(box);
  },
  week(d, pad) {
    pad.append(enter(el("div", "name", "Os próximos dias"), 0));
    const days = d.days, lo = Math.min(...days.map(k => k.min)), hi = Math.max(...days.map(k => k.max)), span = hi - lo || 1, box = el("div", "days");
    days.forEach((k, i) => { const bar = el("div", "range", null, el("i"), el("span", "hi", `${round(k.max)}°`), el("span", "lo", `${round(k.min)}°`));
      bar.style.setProperty("--hi", `${(hi - k.max) / span * 100}%`); bar.style.setProperty("--lo", `${(k.min - lo) / span * 100}%`); bar.style.setProperty("--i", i);
      box.append(enter(el("div", "day" + (i ? "" : " now"), null, el("b", "", k.name), icon(k.scene), bar, el("small", "", k.rain >= 20 ? `${round(k.rain)}%` : "")), i)); });
    pad.append(box);
  },
  agenda(d, pad, card, board) {
    pad.append(enter(el("div", "name", "Seu dia"), 0));
    if (board) {
      if (d.free) { pad.append(enter(el("h2", "", "Dia livre"), 1), enter(el("p", "name", "Nada marcado e nenhuma tarefa."), 2)); return; }
      const list = el("ul", "todo"); let i = 1;
      for (const r of d.reminders) { const li = enter(el("li", "due", null, el("time", "", r.time), el("span", "", r.text)), i++); list.append(li); }
      for (const t of d.tasks) list.append(enter(el("li", "", null, el("span", "", t)), i++));
      while (list.children.length > 5) list.lastChild.remove(); pad.append(list); return;
    }
    const left = d.reminders.length, head = d.free ? "Dia livre" : left ? `${left} lembrete${left > 1 ? "s" : ""}` : `${d.task_count} tarefa${d.task_count > 1 ? "s" : ""}`;
    pad.append(enter(el("h2", "", head), 1));
    const first = 6, last = 24, at = h => clamp((h - first) / (last - first) * 100, 0, 100), rail = enter(el("div", "rail"), 2);
    for (let h = first; h <= last; h += 3) { const e = el("em", "", `${h}h`); e.style.left = `${at(h)}%`; rail.append(e); }
    const now = el("div", "nowline"); now.style.setProperty("--x", `${at(d.now)}%`); rail.append(now);
    d.reminders.slice(0, 4).forEach((r, i) => { const p = enter(el("div", "pin" + (at(r.at) > 55 ? " left" : ""), null, el("div", "", null, el("b", "", r.time), el("span", "", r.text))), 4 + i * 2);
      p.style.setProperty("--x", `${at(r.at)}%`); p.style.setProperty("--lane", i % 2); rail.append(p); });
    pad.append(rail);
    if (d.tasks.length) { const list = el("ul", "todo"); d.tasks.slice(0, 3).forEach((t, i) => list.append(enter(el("li", "", null, el("span", "", t)), 6 + i))); pad.append(list); }
  },
  money(d, pad, card, board) {
    const m = d.dollar, up = m.change > .05, down = m.change < -.05;
    if ((m.history || []).length > 3) { const ch = el("div", "chart"), s = area(m.history, { colour: "#2dd4a0", stroke: 3, top: 40, bottom: 60 }); ch.append(s); card.prepend(ch);
      const [, y] = s.points.at(-1), dot = el("div", "pulse"); dot.style.cssText = `position:absolute;right:-6px;top:calc(${y / 3}% - 6px)`; dot.append(svg("svg", { width: 12, height: 12, overflow: "visible" }, svg("circle", { cx: 6, cy: 6, r: 6, fill: "#fff" }), svg("circle", { cx: 6, cy: 6, r: 6, fill: "#2dd4a0" }))); ch.append(dot); }
    pad.append(enter(el("div", "name", "Dólar hoje"), 0));
    const big = enter(el("div", "big"), 1), n = el("span"); big.append(el("small", "", "R$"), n); count(n, m.value, v => comma(v)); pad.append(big);
    const side = enter(el("div", "side"), 3); side.append(el("span", "tag " + (up ? "up" : down ? "" : "flat"), up || down ? `${up ? "subiu" : "caiu"} ${comma(Math.abs(m.change), 1)}%` : "estável"));
    if (d.euro) side.append(el("span", "", `Euro R$ ${comma(d.euro.value)}`)); if (!board) side.append(el("span", "", `Fechamento de ${d.date}`)); pad.append(side);
  },
  news(d, pad, card, board) {
    const show = item => {
      card.querySelectorAll("img").forEach(n => n.remove()); pad.replaceChildren(); card.classList.toggle("plain", !item.image); card.querySelectorAll(".mark-bg").forEach(n => n.remove());
      if (!item.image) { const m = icon("news"); m.setAttribute("class", "mark-bg"); card.prepend(m); }
      if (item.image) { const i = el("img"); i.src = item.image; i.alt = ""; card.prepend(i); }
      const dots = el("div", "dots"); for (let i = 1; i <= item.total; i++) dots.append(el("i", i === item.index ? "on" : ""));
      pad.append(enter(el("div", "name", item.source), 0), enter(el("h2", "", item.title), 1), enter(el("div", "foot", null, el("span", "", "Clique pra ler"), item.total > 1 ? dots : null), 3));
      card.onclick = () => send("open", { url: item.url });
    };
    show(d);
    if (board && board.length > 1) { let i = 0; const turn = () => { if (!card.isConnected) return; if (!card.matches(":hover")) show(board[i = (i + 1) % board.length]); later(turn, 6500); }; later(turn, 7500); }
  },
  headlines(d, pad) {
    pad.append(enter(el("div", "name", "Mais manchetes"), 0)); const list = el("ul", "list");
    d.items.forEach((n, i) => { const b = el("button", "", null, el("small", "", n.source), el("b", "", n.title)); b.onclick = () => send("open", { url: n.url }); list.append(enter(el("li", "", null, b), 1 + i)); });
    pad.append(list);
  },
  games(d, pad) {
    pad.append(enter(el("div", "name", "Jogos de hoje"), 0));
    d.games.forEach((g, i) => { const crest = s => { if (!s) return el("i"); const n = el("img"); n.src = s; n.alt = ""; return n; };
      const live = g.state === "in", when = el("div", "when", null, el("b", "", g.state === "pre" ? g.time : `${g.home_score} x ${g.away_score}`), el("small", live ? "live" : "", live ? "ao vivo" : g.state === "post" ? "encerrado" : g.league));
      const row = el("div", "match" + (g.mine ? " mine" : "")); row.append(el("div", "side-t", null, crest(g.home_logo), el("span", "", g.home)), when, el("div", "side-t", null, crest(g.away_logo), el("span", "", g.away))); pad.append(enter(row, 1 + i * 2)); });
  },
  pc(d, pad) {
    pad.append(enter(el("div", "name", "Seu PC agora"), 0)); const box = el("div", "dials"), gpu = d.gpu || null;
    const list = [["Processador", d.cpu, ""], ["Memória", d.ram, ""], gpu ? ["Vídeo", gpu.util, `${round(gpu.temp)}°`] : ["Disco", d.disk, ""]];
    list.forEach(([name, v, extra], i) => { v = clamp(Number(v) || 0, 0, 100); const hot = v > 85 ? "#ff6b81" : v > 65 ? "#ffb224" : "var(--c)";
      const arc = c => ({ d: "M22 80 A40 40 0 1 1 78 80", fill: "none", stroke: c, "stroke-width": 9, "stroke-linecap": "round", pathLength: 100 });
      const bar = svg("path", { ...arc(hot), "stroke-dasharray": `${Math.max(.5, v)} 200` }); bar.animate([{ strokeDasharray: "0.5 200" }, { strokeDasharray: `${Math.max(.5, v)} 200` }], { duration: 1500, delay: 350 + i * 130, easing: "cubic-bezier(.2,1,.3,1)", fill: "both" });
      const t = svg("text", { x: 50, y: 62 }); count(t, v, k => `${round(k)}%`, 1400);
      box.append(enter(el("div", "dial", null, svg("svg", { viewBox: "0 0 100 92" }, svg("path", arc("rgb(255 255 255 / .1)")), bar, t), el("p", "", name, extra ? el("small", "", extra) : null)), 1 + i)); });
    pad.append(box);
    const bits = []; if (d.disk != null && gpu) bits.push(`Disco em ${round(d.disk)}%`); if ((d.top || []).length) bits.push(`Usando mais memória: ${d.top.join(", ")}`);
    if (bits.length) pad.append(enter(el("div", "foot", bits.join(". ")), 5));
  },
  music(d, pad, card) {
    const has = !!d.title, disc = el("div", "disc" + (d.playing ? "" : " stop")); if (d.image) { const i = el("img"); i.src = d.image; i.alt = ""; disc.append(i); } else disc.append(el("i"));
    const b = el("button", "play"), paint = () => { b.replaceChildren(icon(d.playing ? "pause" : "play"), document.createTextNode(d.playing ? "Pausar" : "Tocar")); disc.classList.toggle("stop", !d.playing); }; paint();
    const h = el("h2", "", has ? d.title : "Bora de música?"), p = el("p", "", has ? d.artist : "Suas curtidas do Spotify");
    b.onclick = () => { if (!d.title) { send("play_liked"); d.title = "Suas curtidas"; h.textContent = d.title; p.textContent = "Spotify"; d.playing = true; } else { send("media"); d.playing = !d.playing; } paint(); };
    pad.append(enter(disc, 0), el("div", "", null, enter(h, 1), enter(p, 2), enter(b, 3)));
  },
};
function makeCard(kind, d, board) {
  const card = el("article", `card ${kind}`), pad = el("div", "pad"); card.style.setProperty("--c", tintOf(kind, d)); card.append(pad);
  CARDS[kind](d, pad, card, board); return card;
}

/* ── small versions circling the sphere ────────────────────────────── */
const CHIP = {
  greet: d => [icon("greet"), `${d.day} de ${d.month}`], weather: d => [icon(d.scene || "clear"), `${round(d.temp)}°`], week: d => [icon("week"), "Semana"],
  agenda: d => [icon("agenda"), d.free ? "Dia livre" : `${d.reminders.length + d.task_count} na agenda`], money: d => [icon("money"), `R$ ${comma(d.dollar.value)}`],
  news: () => [icon("news"), "Notícias"], games: d => [icon("games"), `${d.games.length} jogo${d.games.length > 1 ? "s" : ""}`], pc: d => [icon("pc"), `CPU ${round(d.cpu)}%`], music: d => [icon("music"), d.title ? "Tocando" : "Música"],
};
function addChip(kind, d) {
  const key = kind === "headlines" ? "news" : kind; if (!CHIP[key] || S.seen.has(key)) return; S.seen.add(key);
  const [i, text] = CHIP[key](d), n = el("div", "chip", null, i, el("span", "", text)); n.style.setProperty("--c", tintOf(key, d));
  $("#front").append(n); S.chips.push({ n, born: S.now, slot: S.chips.length, ang: null }); tone(880 + S.chips.length * 70, 0, .16, .25, "triangle");
}
function moveChips(t) {
  const W = innerWidth, H = innerHeight, R = orb.r * H, N = S.chips.length;
  S.chips.forEach((c, i) => {
    const goal = i / N * Math.PI * 2; c.ang = c.ang == null ? goal : c.ang + (goal - c.ang) * .04;
    const a = c.ang + t * .16, z = Math.sin(a), pop = clamp((t - c.born) / .7, 0, 1), k = 1 - Math.pow(1 - pop, 3), s = (.78 + .24 * z) * (.3 + .7 * k), gone = S.phase === "done" ? 0 : 1;
    const x = orb.x * W + Math.cos(a) * R * 1.46 * k, y = orb.y * H + z * R * .5 * k + Math.sin(t * .8 + i) * 4 + R * .12;
    c.n.style.transform = `translate(${x.toFixed(1)}px,${y.toFixed(1)}px) translate(-50%,-50%) scale(${s.toFixed(3)})`;
    c.n.style.opacity = (gone * k * (z < -.15 ? .42 : 1)).toFixed(2); const layer = z < 0 ? $("#behind") : $("#front"); if (c.n.parentNode !== layer) layer.append(c.n);
  });
}

/* ── caption: one sentence at a time, lit word by word ─────────────── */
const cap = { groups: [], total: 1, t0: 0, len: 1, shown: -1, words: [] };
function caption(text, seconds) {
  const parts = (text.match(/[^.!?]+[.!?]+["”]?(?=\s|$)|[^.!?]+$|\S+/g) || [text]).map(s => s.trim()).filter(Boolean), groups = [];
  for (const p of parts) { const g = groups.at(-1); if (g && (g.length < 34 || p.length < 22) && g.length + p.length < 120) groups[groups.length - 1] = `${g} ${p}`; else groups.push(p); }
  const weigh = w => w.replace(/[\d]/g, "00000").length + (/[.!?:]$/.test(w) ? 5 : /,$/.test(w) ? 2 : 1); let acc = 0;
  cap.groups = groups.map(g => g.split(/\s+/).map(w => { const o = { w, at: acc }; acc += weigh(w); return o; }));
  Object.assign(cap, { total: acc || 1, t0: S.now, len: Math.max(.5, seconds), shown: -1 });
}
function showGroup(i) {
  const box = $("#caption"); box.querySelectorAll("p").forEach(p => { p.classList.add("off"); setTimeout(() => p.remove(), 350); });
  cap.shown = i; const p = el("p", "new"); cap.words = cap.groups[i].map((o, j) => { const s = el("span", "", o.w); p.append(s, " "); return s; }); box.append(p);
}
function stepCaption() {
  if (!cap.groups.length) return; const pos = clamp((S.now - cap.t0) / cap.len, 0, 1) * cap.total; let g = 0;
  cap.groups.forEach((ws, i) => { if (pos >= ws[0].at) g = i; }); if (g !== cap.shown) showGroup(g);
  cap.groups[g].forEach((o, i) => { if (pos >= o.at || S.phase === "done") cap.words[i].classList.add("on"); });
}
function say(text) { cap.groups = [String(text).split(/\s+/).map(w => ({ w, at: 0 }))]; Object.assign(cap, { total: 1, t0: S.now, len: .1, shown: -1 }); }

/* ── phases ────────────────────────────────────────────────────────── */
function phase(p) { S.phase = p; body.dataset.phase = p; place(); status(); }
function status(text) {
  text = text || { boot: "", play: S.muted ? "Sem som" : "Falando", done: "Ouvindo" }[S.phase]; const bars = el("i"); for (let i = 0; i < 5; i++) bars.append(el("b")); $("#status").replaceChildren(bars, el("span", "", text));
}
function tint(c) { S.tint = c; root.style.setProperty("--t", c); }
function clearAll() {
  S.timers.forEach(clearTimeout); S.timers.clear(); skies.clear(); S.chips.forEach(c => c.n.remove()); Object.assign(S, { chips: [], focus: null, focusKind: "", levels: [], segments: [], index: -1 }); S.seen.clear();
  for (const s of ["#stage", "#board", "#caption", "#opening h1", "#opening ul"]) $(s).replaceChildren(); cap.groups = []; $("#line i").style.setProperty("--p", 0);
}
function boot({ hello, name, accent, sources }) {
  clearAll(); body.classList.remove("closing"); S.accent = accent; root.style.setProperty("--a", accent); tint(accent); phase("boot"); Object.assign(orb, { x: .5, y: .48, r: .3, made: 0 }); bootAt = S.now;
  const o = $("#opening"), h = $("h1", o), who = $(".who", o); o.getAnimations({ subtree: true }).forEach(a => a.cancel()); o.style.display = ""; who.textContent = name || "";
  $(".beam", o).animate([{ scale: "0 1", opacity: 1 }, { scale: "1 1", opacity: 1, offset: .45 }, { scale: "1 60", opacity: 0 }], { duration: 1100, easing: "cubic-bezier(.7,0,.2,1)", fill: "both" });
  [...hello].forEach((c, i) => { const s = el("span", "", c); h.append(s);
    s.animate([{ opacity: 0, fontStretch: "50%", fontWeight: 200, transform: "translateY(40%) scaleY(1.6)" }, { opacity: 1, fontStretch: "125%", fontWeight: 800, transform: "none" }], { duration: 1300, delay: 520 + i * 65, easing: "cubic-bezier(.16,1,.3,1)", fill: "both" }); });
  who.animate([{ opacity: 0, letterSpacing: "1.2em" }, { opacity: 1, letterSpacing: ".02em" }], { duration: 1200, delay: 1150, easing: "cubic-bezier(.16,1,.3,1)", fill: "both" });
  sources.forEach(([key, label], i) => { const li = el("li", "", label); li.dataset.key = key; $("ul", o).append(li); li.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 400, delay: 1500 + i * 80, fill: "both" }); });
  whoosh(1.5, 120, 3200, .6); tone(55, .1, 1.8, .7, "sine", 110); [523, 659, 784].forEach((f, i) => tone(f, .75 + i * .12, 1.1, .22, "triangle"));
}
let bootAt = 0;
function source({ name, ok }) { const li = $(`#opening li[data-key="${name}"]`); if (li) { li.classList.add(ok ? "ok" : "no"); if (ok) tone(1100, 0, .09, .16, "triangle"); } }
function start({ total }) {
  S.total = total; const o = $("#opening");
  $("h1", o).childNodes.forEach((s, i) => s.animate([{ opacity: 1, fontStretch: "125%", transform: "none" }, { opacity: 0, fontStretch: "50%", transform: "translateY(-70%)" }], { duration: 480, delay: i * 22, easing: "cubic-bezier(.6,0,.9,.4)", fill: "both" }));
  for (const n of [$(".who", o), ...o.querySelectorAll("li")]) n.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 300, fill: "both" }); later(() => { o.style.display = "none"; }, 800);
  phase("play"); whoosh(.8, 1800, 260, .4);
}
function segment(seg) {
  S.index = seg.index; S.segments.push(seg); const old = S.focus, oldSeg = S.focusSeg, stage = $("#stage"), flip = old && S.focusKind === "news" && seg.kind === "news";
  const s = stage.getBoundingClientRect(), dx = orb.tx * innerWidth - (s.left + s.width / 2), dy = orb.ty * innerHeight - (s.top + s.height / 2);
  if (old) { skies.forEach(k => { if (old.contains(k.node)) later(() => skies.delete(k), 600); });
    const a = flip ? old.animate([{ transform: "none", opacity: 1 }, { transform: "translateX(-34%) translateZ(-420px) rotateY(48deg)", opacity: 0 }], { duration: 520, easing: "cubic-bezier(.5,0,.75,0)", fill: "forwards" })
      : old.animate([{ transform: "none", opacity: 1 }, { transform: `translate(${dx}px,${dy}px) scale(.1) rotateY(-75deg) rotateZ(-6deg)`, opacity: 0 }], { duration: 560, easing: "cubic-bezier(.55,0,.85,.35)", fill: "forwards" });
    a.onfinish = () => old.remove(); if (!flip) later(() => addChip(oldSeg.kind, oldSeg.card), 420); }
  S.focus = null; S.focusKind = seg.kind; S.focusSeg = seg;
  if (CARDS[seg.kind]) {
    const card = makeCard(seg.kind, seg.card); stage.append(card); S.focus = card; tint(tintOf(seg.kind, seg.card));
    card.animate(flip ? [{ transform: "translateX(46%) translateZ(-420px) rotateY(-52deg)", opacity: 0 }, { transform: "none", opacity: 1 }]
      : [{ transform: `translate(${dx}px,${dy}px) scale(.08) rotateY(80deg) rotateZ(10deg)`, opacity: 0 }, { opacity: 1, offset: .22 }, { transform: "none", opacity: 1 }], { duration: 1250, delay: old ? 130 : 0, easing: SPRING, fill: "backwards" });
    whoosh(.5, 500, 2200, .3); tone(660, .28, .3, .16, "sine", 990);
  } else tint(S.accent);
  S.levels = []; caption(seg.text, seg.estimate); $("#line i").style.setProperty("--p", (seg.index + 1) / S.total);
}
function voice({ seconds, levels, delay }) { S.levels = levels || []; S.levelsAt = S.now + (delay || 0); cap.t0 = S.now + (delay || 0); cap.len = Math.max(.5, seconds); }
function finish({ text }) {
  if (S.focus) { S.focus.remove(); S.focus = null; } skies.clear(); $("#stage").replaceChildren(); phase("done"); tint(S.accent); S.levels = [];
  const by = {}, news = []; for (const s of S.segments) { if (s.kind === "news") news.push(s.card); else by[s.kind] = s.card; } if (by.weather && by.week) by.weather.days = by.week.days;
  const top = [], low = []; const add = (row, kind, d, f, extra) => { if (d) row.push([kind, d, f, extra || true]); };
  add(top, "weather", by.weather, 1.25); add(top, "news", news[0], 1.25, news); add(top, "headlines", by.headlines, .95); add(low, "agenda", by.agenda, 1); add(low, "money", by.money, 1); add(low, "games", by.games, 1.1); add(low, "pc", by.pc, 1.15); add(low, "music", by.music, 1.15);
  if (!top.length) add(top, "greet", by.greet, 1); const board = $("#board"); board.replaceChildren(); let n = 0;
  for (const [row, cls] of [[top, "row1"], [low, "row2"]]) { if (!row.length) continue; const box = el("div", cls); board.append(box);
    for (const [kind, d, f, extra] of row) { const slot = el("div", "slot"); slot.style.setProperty("--f", f); slot.style.setProperty("--n", n++); box.append(slot); slot.append(makeCard(kind, d, extra)); } }
  board.querySelectorAll(".slot").forEach(s => { const r = s.getBoundingClientRect(); s.style.setProperty("--dx", `${orb.x * innerWidth - r.left - r.width / 2}px`); s.style.setProperty("--dy", `${orb.y * innerHeight - r.top - r.height / 2}px`); });
  say(text); whoosh(1, 260, 2600, .45); [523, 659, 784, 1047].forEach((f, i) => tone(f, .15 + i * .09, 1.3, .2, "triangle"));
}
function mute(on) { S.muted = !!on; body.classList.toggle("muted", S.muted); $("#b-mute").replaceChildren(icon(S.muted ? "mute" : "sound")); if (S.muted) S.levels = []; status(); }
function listening() { say("Pode falar, tô ouvindo."); status("Ouvindo você"); later(() => status(), 8000); tone(700, 0, .14, .4, "sine", 1050); }

/* ── frame ─────────────────────────────────────────────────────────── */
let last = 0, slow = 0, frames = 0; S.now = 0;
const mouse = { x: 0, y: 0, sx: 0, sy: 0 };
function frame(ms) {
  const t = ms / 1000, dt = Math.min(.1, t - last); last = t; S.now = t;
  if (!S.lite && frames++ > 40) { slow += ((dt > .034 ? 1 : 0) - slow) * .02; if (slow > .6) { S.lite = true; body.classList.add("lite"); resize(); send("log", { text: "lite" }); } }
  let want = 0;
  if (S.levels.length) { const i = Math.floor((t - S.levelsAt) * 25); if (i >= 0 && i < S.levels.length) want = S.levels[i]; }
  else if (S.phase === "boot") want = .15 + .1 * Math.sin(t * 3); else if (S.phase === "done") want = .12 + .08 * Math.sin(t * 2);
  S.level += (want - S.level) * (1 - Math.exp(-dt * (want > S.level ? 24 : 9)));
  const e = 1 - Math.exp(-dt * 4.2); orb.x = mix(orb.x, orb.tx, e); orb.y = mix(orb.y, orb.ty, e); orb.r = mix(orb.r, orb.tr, e);
  if (S.phase !== "idle") orb.made = Math.min(1, orb.made + dt / 2.1);
  const target = rgb(/^#[0-9a-f]{6}$/i.test(S.tint) ? S.tint : S.accent), base = rgb(S.accent); orb.colour = orb.colour.map((c, i) => mix(c, mix(base[i], target[i], .6), 1 - Math.exp(-dt * 3)));
  root.style.setProperty("--ax", `${(orb.x * 100 / 1.4 + 14.3).toFixed(2)}%`); root.style.setProperty("--ay", `${(orb.y * 100 / 1.4 + 14.3).toFixed(2)}%`);
  drawOrb(t); moveChips(t); stepCaption(); skies.forEach(s => s.node.isConnected ? s.draw(t) : 0);
  mouse.sx = mix(mouse.sx, mouse.x, 1 - Math.exp(-dt * 5)); mouse.sy = mix(mouse.sy, mouse.y, 1 - Math.exp(-dt * 5));
  $("#stage").style.transform = `translateY(${(Math.sin(t * .7) * 5).toFixed(1)}px)`; const f = S.focus; if (f) { f.style.rotate = "none"; f.parentNode.style.perspectiveOrigin = `${50 - mouse.sx * 60}% ${50 - mouse.sy * 60}%`; f.style.transform = `rotateY(${(mouse.sx * 6 + Math.sin(t * .5) * 1.4).toFixed(2)}deg) rotateX(${(-mouse.sy * 5).toFixed(2)}deg)`; }
  $("#status").querySelectorAll("i b").forEach((b, i) => b.style.setProperty("--l", (.15 + .85 * clamp(S.level * (.7 + .5 * Math.sin(t * 9 + i * 1.9)), 0, 1)).toFixed(2)));
  requestAnimationFrame(frame);
}
function tick() {
  const n = new Date(), pad = v => String(v).padStart(2, "0"); $("#clock b").textContent = `${pad(n.getHours())}:${pad(n.getMinutes())}`;
  $("#clock span").textContent = n.toLocaleDateString("pt-BR", { weekday: "long", day: "numeric", month: "long" });
}

/* ── controls ──────────────────────────────────────────────────────── */
$("#b-close").append(icon("close")); $("#b-skip").append(icon("skip")); $("#b-replay").append(icon("replay")); $("#mic").append(icon("mic"));
$("#b-close").onclick = () => send("close"); $("#b-skip").onclick = () => send("skip"); $("#b-replay").onclick = () => send("replay"); $("#b-mute").onclick = () => send("mute");
$("#mic").onclick = () => { send("mic"); listening(); };
addEventListener("keydown", e => {
  if (e.key === "Escape") send("close"); else if (e.key === "m" || e.key === "M") send("mute");
  else if (e.key === "ArrowRight" || (e.key === " " && document.activeElement === body)) send("skip"); else return; e.preventDefault();
});
addEventListener("mousemove", e => { mouse.x = e.clientX / innerWidth - .5; mouse.y = e.clientY / innerHeight - .5; });
addEventListener("resize", resize); addEventListener("contextmenu", e => e.preventDefault()); addEventListener("dragstart", e => e.preventDefault());

setupGL(); resize(); tick(); setInterval(tick, 5000); mute(false); requestAnimationFrame(frame);
window.dxs = { boot, source, start, segment, voice, finish, reply: ({ text }) => say(text), mute: ({ on }) => mute(on), close: () => { body.classList.add("closing"); whoosh(.35, 1600, 200, .3); }, accent: ({ colour }) => { S.accent = colour; root.style.setProperty("--a", colour); tint(colour); } };
send("ready");
})();
