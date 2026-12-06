/* AV Tools - motion and depth. Pure CSS transforms driven by the pointer, no 3D engine. */
(() => {
'use strict';
const $ = (s, r = document) => r.querySelector(s);
const root = document.documentElement;
const fine = matchMedia('(hover:hover) and (pointer:fine)').matches;
const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
const TILT = '.panel,.job,.hrow,.drop,.dl,.slab';
const set = (el, k, v) => el.style.setProperty(k, v);

/* ---- build the orbiting rings ---- */
function ring(id, n) {
  const spin = $('.spin', $(id)); if (!spin) return;
  for (let i = 0; i < n; i++) { const b = document.createElement('b'); set(b, '--a', (360 / n * i) + 'deg'); set(b, '--i', i); spin.append(b); }
}
ring('#ring', 40); ring('#dots', 16);

/* ---- pointer: spotlight, parallax, object rotation, extruded type ---- */
let tx = 0, ty = 0, px = 0, py = 0, raf = 0, cur = null;
const obj = $('#obj');
function frame() {
  raf = 0;
  px += (tx - px) * .1; py += (ty - py) * .1;
  set(root, '--px', px.toFixed(3)); set(root, '--py', py.toFixed(3));
  set(root, '--ex', (-px * 2.2).toFixed(2)); set(root, '--ey', (1 - py * 1.1).toFixed(2));
  if (obj) { set(obj, '--ox', (-py * 46).toFixed(1) + 'deg'); set(obj, '--oy', (px * 60).toFixed(1) + 'deg'); }
  if (Math.abs(tx - px) > .001 || Math.abs(ty - py) > .001) raf = requestAnimationFrame(frame);
}
function release(el) { el.classList.remove('tilting'); ['--rx', '--ry', '--go'].forEach(k => el.style.removeProperty(k)); }
function tilt(e) {
  const el = e.target.closest ? e.target.closest(TILT) : null;
  if (el !== cur) { if (cur) release(cur); cur = el; if (el) el.classList.add('tilting'); }
  if (!el) return;
  const r = el.getBoundingClientRect();
  const x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height;
  const deg = Math.min(9, 2600 / Math.max(r.width, 320));
  set(el, '--rx', ((.5 - y) * deg * 2).toFixed(2) + 'deg'); set(el, '--ry', ((x - .5) * deg * 2).toFixed(2) + 'deg');
  set(el, '--gx', (x * 100).toFixed(1) + '%'); set(el, '--gy', (y * 100).toFixed(1) + '%'); set(el, '--go', 1);
}
const dock = $('#nav');
function magnify(e) {
  if (!dock) return;
  const r = dock.getBoundingClientRect();
  const near = e.clientY > r.top - 40 && e.clientY < r.bottom + 20;
  dock.querySelectorAll('button').forEach(b => {
    const c = b.getBoundingClientRect(), dx = e.clientX - (c.left + c.width / 2);
    set(b, '--m', near ? (1 + .55 * Math.exp(-(dx * dx) / (2 * 54 * 54))).toFixed(3) : 1);
  });
}
if (fine && !calm) {
  addEventListener('pointermove', e => {
    tx = e.clientX / innerWidth - .5; ty = e.clientY / innerHeight - .5;
    set(root, '--sx', e.clientX + 'px'); set(root, '--sy', e.clientY + 'px');
    if (!raf) raf = requestAnimationFrame(frame);
    tilt(e); magnify(e);
  }, { passive: true });
  root.addEventListener('pointerleave', () => { if (cur) release(cur); cur = null; tx = ty = 0; if (!raf) raf = requestAnimationFrame(frame); dock && dock.querySelectorAll('button').forEach(b => b.style.removeProperty('--m')); });
}

/* ---- press ripple ---- */
addEventListener('pointerdown', e => {
  const b = e.target.closest && e.target.closest('.btn,.chip,.ib'); if (!b || calm) return;
  const r = b.getBoundingClientRect(), s = document.createElement('i');
  s.className = 'ripple'; s.style.left = (e.clientX - r.left) + 'px'; s.style.top = (e.clientY - r.top) + 'px';
  b.append(s); s.addEventListener('animationend', () => s.remove());
});

/* ---- entrance ---- */
function appear(scope, sel) {
  const els = Array.isArray(scope) ? scope : [...scope.querySelectorAll(sel)];
  els.forEach((el, i) => { el.classList.remove('in'); el.classList.add('ap'); set(el, '--i', Math.min(i, 12)); });
  if (els[0]) void els[0].offsetWidth;
  requestAnimationFrame(() => requestAnimationFrame(() => els.forEach(el => el.classList.add('in'))));
  setTimeout(() => els.forEach(el => { el.classList.remove('ap', 'in'); el.style.removeProperty('--i'); }), 2200);
}
function title(el) {
  if (!el) return;
  const t = el.dataset.t || (el.dataset.t = el.textContent.trim());
  el.setAttribute('aria-label', t); el.textContent = '';
  let n = 0;
  t.split(' ').forEach((w, wi, a) => {
    const sw = document.createElement('span'); sw.className = 'w'; sw.setAttribute('aria-hidden', 'true');
    [...w].forEach(c => { const s = document.createElement('span'); s.className = 'ch'; set(s, '--i', n++); s.textContent = c; sw.append(s); });
    el.append(sw); if (wi < a.length - 1) el.append(' ');
  });
  el.classList.remove('in'); void el.offsetWidth; el.classList.add('in');
}
function view(v) {
  const sec = $('#v-' + v); if (!sec) return;
  title($('.xtitle', sec));
  appear(sec, '.head p,.head .btn,.stage,.slab,.hint,.panel,.job,.hrow,.drop,.searchbar,.sec,.empty:not([hidden])');
}

/* ---- dock puck, fly-to-queue, energy ---- */
function puck() {
  const b = $('#nav [aria-current=page]'), p = $('#puck'); if (!b || !p) return;
  p.style.width = b.offsetWidth + 'px'; p.style.transform = `translateX(${b.offsetLeft}px)`;
}
addEventListener('resize', puck);
function flyTo(from, to) {
  if (calm || !from || !to) return;
  const a = from.getBoundingClientRect(), b = to.getBoundingClientRect();
  const sx = a.left + a.width / 2, sy = a.top + a.height / 2, ex = b.left + b.width / 2, ey = b.top + b.height / 2;
  const mx = (sx + ex) / 2 + (Math.random() * 90 - 45), my = Math.min(sy, ey) - 140;
  const o = document.createElement('i'); o.className = 'orb-fly'; document.body.append(o);
  o.animate([
    { transform: `translate(${sx}px,${sy}px) scale(.4)`, opacity: 0 },
    { transform: `translate(${sx}px,${sy - 36}px) scale(1.25)`, opacity: 1, offset: .2 },
    { transform: `translate(${mx}px,${my}px) scale(1)`, opacity: 1, offset: .6 },
    { transform: `translate(${ex}px,${ey}px) scale(.3)`, opacity: .9 }
  ], { duration: 900, easing: 'cubic-bezier(.5,0,.3,1)' }).finished.then(() => {
    o.remove(); to.animate([{ scale: 1 }, { scale: 1.35 }, { scale: 1 }], { duration: 480, easing: 'ease-out' });
  }).catch(() => o.remove());
}
function energy(n) { set(root, '--energy', n > 0 ? Math.min(3, 1.7 + n * .4).toFixed(2) : 1); }
function live(on) { const s = $('#stage'); if (s) s.classList.toggle('live', on); }

window.FX = { appear, title, view, puck, flyTo, energy, live };
})();
