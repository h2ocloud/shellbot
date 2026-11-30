/* office_holiday_draw.js — the office's festival decorations (Canvas2D drawings; no DOM, no network, no clock of its own).
 *
 * web/office.html makes one with `SFOfficeHolidayDraw.make({ P, poly, ellipse, box, wq, fquad, hash2, V, RM, T })` (its own projection and
 * drawing helpers, so the decorations follow the camera and the 3D / flat morph like everything else) and calls the parts where the
 * office draws that thing: the tree and the gifts with the lobby's furniture, the wreaths and the string of lights with a room's walls,
 * a hat over a person's head, the banner on the lobby wall, confetti on the floor. Only festivals in SETS draw anything; the calendar
 * (office_holidays.js) knows more of them, and a festival with no entry here draws nothing (no half-made decorations). A later batch
 * adds an entry and its parts.
 *
 * Rules every part keeps: nothing is drawn in the far (zoomed-out) view except the tree; a hat is drawn over the head and never touches
 * what the person wears (the accessory store is not read or written); no flags or political symbols; the red of a hat and a bow is
 * a deep red, not the status red; the lights twinkle slowly from the office's own clock and hold still under "reduce motion".
 * `stats` counts what the last frame drew (tests read it; reset() clears it at the start of a frame).
 */
(function (root) {
  'use strict';

  // The parts each festival draws. `hat` names the hat; every other flag is a part.
  const SETS = {
    christmas: { tree: true, gifts: true, wreaths: true, lights: true, hat: 'santa' },
    newyear: { hat: 'party', confetti: true, banner: true },
  };
  const has = id => !!SETS[id];

  // One bulb's brightness (0.45 – 1) at time t (seconds): slow, about 7 seconds a round, each bulb on its own phase; still when `still`.
  const bulbAlpha = (i, t, still) => still ? .92 : .45 + .55 * (.5 + .5 * Math.sin(t * .85 + i * 2.1));
  const BULBS = ['#f2cf8a', '#7fcf8e', '#6f9df0', '#e58fb8'];     // warm white, green, blue, pink (a little deeper than white: they must show on the light walls too)
  const PARTY = ['#7aa2f7', '#bb9af7', '#73daca', '#f5a8d4'];
  const CONFETTI = ['#7aa2f7', '#bb9af7', '#73daca', '#f5a8d4', '#c3e88d', '#89ddff', '#e8e4d6'];
  const SANTA = '#b83a3f', SANTA_D = '#962f34', FUR = '#f2f0ea';

  function make(E) {
    const { P, poly, ellipse, box, wq, fquad, hash2, V } = E, RM = !!E.RM, T = () => E.T();
    const stats = { tree: 0, gifts: 0, wreaths: 0, bulbs: 0, hats: 0, banner: 0, confetti: 0, bannerText: '' };
    const reset = () => { for (const k in stats) stats[k] = k === 'bannerText' ? '' : 0; };
    const lerp = (a, b, k) => a + (b - a) * k;

    // A frame lying in a wall: local (a, b) = (px along the wall at the iso scale, z px downward) from the world point (wx, wy) at height z.
    // Text and round things are drawn in it, so they lean with the wall in 3D and lie straight in the flat view.
    function wallFrame(x, wx, wy, z, dx, dy) {
      const O = P(wx, wy, z), A = P(wx + dx, wy + dy, z), Z = P(wx, wy, z - 1);
      x.save(); x.transform((A.x - O.x) / 32, (A.y - O.y) / 32, Z.x - O.x, Z.y - O.y, O.x, O.y);
      return { unit: Math.hypot(A.x - O.x, A.y - O.y) / 32 };
    }

    // ── the tree ──
    // pos: floor point (world units). Drawn in screen space like the desk accessories: the same in 3D and flat. `far`: the plain tree only.
    function tree(x, pos, far) {
      const p = P(pos.x, pos.y, 0), t = T();
      x.save(); x.translate(p.x, p.y); x.scale(1.2, 1.2);
      ellipse(x, 0, 1, 17, 6.4, 'rgba(0,0,0,.26)');
      x.fillStyle = '#6b4a33'; x.fillRect(-3, -9, 6, 9);
      const tiers = [[-7, -28, 18, '#3f7a4c', '#2e5f3b'], [-21, -42, 14.5, '#4a8a56', '#37704a'], [-35, -55, 10.5, '#58996a', '#42805a']];
      for (const [yb, yt, hw, lt, dk] of tiers) {
        poly(x, [{ x: -hw, y: yb }, { x: 0, y: yt }, { x: 0, y: yb + 3 }], lt); poly(x, [{ x: 0, y: yb + 3 }, { x: 0, y: yt }, { x: hw, y: yb }], dk);
      }
      const star = (cx, cy, R) => { const pts = []; for (let i = 0; i < 10; i++) { const a = -Math.PI / 2 + i * Math.PI / 5, r = i % 2 ? R * .45 : R; pts.push({ x: cx + Math.cos(a) * r, y: cy + Math.sin(a) * r }); } poly(x, pts, '#f3e2a0'); };
      star(0, -59, 5.2);
      stats.tree++;
      if (far) { x.restore(); return; }
      [[-7, -15, '#cdb98a'], [8, -19, '#7aa2f7'], [-3, -27, '#e9a0c4'], [6, -33, '#cdb98a'], [-7, -35, '#c0caf5'], [2, -47, '#7aa2f7'], [-3, -44, '#cdb98a']].forEach(([ox, oy, c]) => { ellipse(x, ox, oy, 1.9, 1.9, c); ellipse(x, ox - .5, oy - .6, .6, .6, 'rgba(255,255,255,.6)'); });
      let n = 0;     // the lights: four to a tier, on their own phases, slowly
      for (const [yb, yt, hw] of tiers) for (let k = 0; k < 4; k++, n++) {
        const q = lerp(-.72, .72, (k + .5) / 4), bx = q * hw, by = yb + (yt - yb) * (1 - Math.abs(q)) * .55 + (k % 2 ? -2.5 : 0), a = bulbAlpha(n, t, RM);
        ellipse(x, bx, by, 3.6, 3.6, `rgba(255,244,214,${(a * .22).toFixed(3)})`); ellipse(x, bx, by, 1.5, 1.5, BULBS[n % 4]); x.globalAlpha = a; ellipse(x, bx, by, 1.1, 1.1, '#ffffff'); x.globalAlpha = 1;
      }
      stats.bulbs += n;
      x.restore();
    }

    // The gifts under the tree: pos is the tree's floor point; they stand in front of it.
    function gifts(x, pos) {
      const G = [[-.62, .42, .34, .3, 10, '#4f8f8a', '#e6e9f5'], [-.1, .62, .3, .3, 13, '#8a7fc8', '#efe9d8'], [.5, .38, .3, .28, 8, '#6a9fc8', '#efe9d8'], [.18, .2, .22, .22, 6, '#c8a07b', '#e6e9f5']];
      for (const [dx, dy, w, h, H, col, rib] of G) {
        const gx = pos.x + dx, gy = pos.y + dy;
        box(x, gx, gy, w, h, 0, H, { t: col, l: col, r: col }, 'rgba(0,0,0,.2)');
        poly(x, wq(gx, gy + h, gx + w, gy + h, 0, 1, 0, H), 'rgba(0,0,0,.12)'); poly(x, wq(gx + w, gy, gx + w, gy + h, 0, 1, 0, H), 'rgba(0,0,0,.3)');
        poly(x, wq(gx, gy + h, gx + w, gy + h, .42, .58, 0, H), rib); poly(x, wq(gx + w, gy, gx + w, gy + h, .42, .58, 0, H), 'rgba(230,233,245,.6)');
        poly(x, fquad(gx + w * .42, gy, gx + w * .58, gy + h, H), rib); poly(x, fquad(gx, gy + h * .42, gx + w, gy + h * .58, H), rib);
        stats.gifts++;
      }
    }

    // ── walls: a string of lights along the top, and wreaths ──
    // r: the room; W: its walls ({back, left}, each {x0, y0, x1, y1}); wreaths: where on the wall to hang them ([{ wall: 'back'|'left', u }] u = 0..1 along it).
    function lights(x, r, W) {
      const t = T(), zTop = r.wallH - 5; let n = stats.bulbs;
      for (const key of ['back', 'left']) {
        const s = W[key]; if (!s) continue;
        const len = Math.hypot(s.x1 - s.x0, s.y1 - s.y0), swags = Math.max(1, Math.round(len / 1.7)), per = 3, pts = [];
        for (let k = 0; k <= swags * per; k++) {
          const u = k / (swags * per), v = (k % per) / per, sag = Math.sin(v * Math.PI) * 4.5;
          pts.push({ ...P(lerp(s.x0, s.x1, u), lerp(s.y0, s.y1, u), zTop - sag), i: k, hook: k % per === 0 });
        }
        x.strokeStyle = 'rgba(20,48,32,.8)'; x.lineWidth = 1; x.beginPath(); pts.forEach((q, j) => j ? x.lineTo(q.x, q.y) : x.moveTo(q.x, q.y)); x.stroke();
        for (const q of pts) {
          if (q.hook) { ellipse(x, q.x, q.y, 1.2, 1.2, '#2b3a2f'); continue; }
          const a = bulbAlpha(n, t, RM), c = BULBS[n % 4];
          ellipse(x, q.x, q.y + 1.8, 3.4, 3.4, `rgba(255,244,214,${(a * .2).toFixed(3)})`); ellipse(x, q.x, q.y + 1.8, 1.5, 1.8, c); x.globalAlpha = a; ellipse(x, q.x - .3, q.y + 1.4, .7, .7, '#ffffff'); x.globalAlpha = 1; n++;
        }
      }
      stats.bulbs = n;
    }
    function wreath(x, wx, wy, dx, dy, z, rz) {
      const f = wallFrame(x, wx, wy, z, dx, dy), rx = rz / (f.unit || 1);                   // a circle: rz screen px high, and as many px long along the wall
      x.beginPath(); x.ellipse(0, 0, rx, rz, 0, 0, 6.2832); x.ellipse(0, 0, rx * .56, rz * .56, 0, 0, 6.2832, true); x.fillStyle = '#2f6b44'; x.fill('evenodd');
      x.beginPath(); x.ellipse(0, 0, rx * .98, rz * .98, 0, Math.PI * 1.1, Math.PI * 1.9); x.strokeStyle = '#58996a'; x.lineWidth = .9; x.stroke();
      [[-.55, -.62, '#cdb98a'], [.62, -.42, '#c0caf5'], [.2, .78, '#cdb98a'], [-.78, .25, '#e9a0c4'], [.8, .35, '#7aa2f7']].forEach(([ux, uy, c]) => { x.beginPath(); x.ellipse(ux * rx * .78, uy * rz * .78, rx * .14, rz * .14, 0, 0, 6.2832); x.fillStyle = c; x.fill(); });
      x.fillStyle = SANTA; x.beginPath(); x.ellipse(-rx * .22, rz * .9, rx * .26, rz * .17, -.5, 0, 6.2832); x.ellipse(rx * .22, rz * .9, rx * .26, rz * .17, .5, 0, 6.2832); x.fill();
      x.fillStyle = SANTA_D; x.beginPath(); x.ellipse(0, rz * .88, rx * .1, rz * .12, 0, 0, 6.2832); x.fill();
      x.restore(); stats.wreaths++;
    }
    // hang: the wreaths this room gets, as {wx, wy, dx, dy, z}; the office page decides where (it knows the windows and the wall pieces)
    function walls(x, r, W, hang) {
      lights(x, r, W);
      for (const h of hang || []) wreath(x, h.wx, h.wy, h.dx, h.dy, h.z, h.rz || 8);
    }

    // ── a hat over a head (x is at the head's centre; r its radius) ──
    function hat(x, id, r, seed) {
      const kind = SETS[id] && SETS[id].hat; if (!kind) return;
      x.save(); x.translate(r * .08, -r * .74); x.rotate(.16);
      if (kind === 'santa') {
        x.beginPath(); x.moveTo(-r * .76, 0); x.bezierCurveTo(-r * .72, -r * 1.1, r * .1, -r * 1.5, r * .72, -r * 1.12); x.quadraticCurveTo(r * .98, -r * .62, r * .78, 0); x.closePath(); x.fillStyle = SANTA; x.fill();
        x.beginPath(); x.moveTo(r * .1, 0); x.bezierCurveTo(r * .1, -r * .9, r * .3, -r * 1.3, r * .72, -r * 1.12); x.quadraticCurveTo(r * .98, -r * .62, r * .78, 0); x.closePath(); x.fillStyle = SANTA_D; x.fill();
        x.fillStyle = FUR; x.beginPath(); x.roundRect(-r * .9, -r * .12, r * 1.8, r * .36, r * .18); x.fill(); ellipse(x, r * .74, -r * 1.12, r * .22, r * .22, FUR);
      } else {
        const c = PARTY[Math.floor(hash2(seed || 0, 11) * PARTY.length) % PARTY.length];
        poly(x, [{ x: -r * .58, y: 0 }, { x: 0, y: -r * 1.6 }, { x: r * .58, y: 0 }], c);
        x.fillStyle = 'rgba(255,255,255,.55)'; for (const [y0, k] of [[-r * .38, .62], [-r * .86, .37]]) { x.beginPath(); x.moveTo(-r * .58 * k, y0); x.lineTo(r * .58 * k, y0); x.lineTo(r * .58 * k * .86, y0 - r * .2); x.lineTo(-r * .58 * k * .86, y0 - r * .2); x.closePath(); x.fill(); }
        for (let i = 0; i < 5; i++) ellipse(x, -r * .4 + i * r * .2, -r * .04, r * .1, r * .1, '#f4f6ff'); ellipse(x, 0, -r * 1.64, r * .2, r * .2, '#f4f6ff');
      }
      x.restore(); stats.hats++;
    }

    // ── New Year ──
    // The banner on the lobby wall: a wall segment {x0, y0, x1, y1} (back wall) between z1 and z2; `year` the coming year; `zh` / `en` the words.
    function banner(x, s, z1, z2, year, zh, en) {
      const dx = (s.x1 - s.x0) / Math.hypot(s.x1 - s.x0, s.y1 - s.y0), dy = (s.y1 - s.y0) / Math.hypot(s.x1 - s.x0, s.y1 - s.y0), wlen = Math.hypot(s.x1 - s.x0, s.y1 - s.y0);
      const f = wallFrame(x, s.x0, s.y0, z2, dx, dy), W = wlen * 32, H = z2 - z1;
      x.strokeStyle = '#8a7968'; x.lineWidth = .8; x.beginPath(); x.moveTo(W * .12, 0); x.lineTo(W * .12, -3); x.moveTo(W * .88, 0); x.lineTo(W * .88, -3); x.stroke();
      x.fillStyle = '#31416e'; x.fillRect(0, 0, W, H); x.strokeStyle = '#d6b45c'; x.lineWidth = 1; x.strokeRect(1.5, 1.5, W - 3, H - 3);
      x.beginPath(); x.moveTo(0, H); x.lineTo(W * .08, H + 4); x.lineTo(W * .16, H); x.moveTo(W * .84, H); x.lineTo(W * .92, H + 4); x.lineTo(W, H); x.fillStyle = '#31416e'; x.fill();
      x.textAlign = 'center'; x.textBaseline = 'alphabetic'; x.fillStyle = '#f4f6ff';
      const font = E.FONT || 'sans-serif';
      x.font = `800 ${(H * .36).toFixed(1)}px ${font}`; x.fillText(zh, W / 2, H * .4);
      x.fillStyle = '#d6b45c'; x.font = `700 ${(H * .17).toFixed(1)}px ${font}`; x.fillText(en, W / 2, H * .64);
      x.fillStyle = '#f4f6ff'; x.font = `800 ${(H * .24).toFixed(1)}px ${font}`; x.fillText(String(year), W / 2, H * .9);
      x.restore(); stats.banner++; stats.bannerText = `${zh} ${en} ${year}`;
      return f;
    }
    // Confetti on the floor of a rectangle (world units): fixed pieces, no motion.
    function confetti(x, rect, n) {
      for (let i = 0; i < n; i++) {
        const wx = rect.x0 + hash2(i, 3) * (rect.x1 - rect.x0), wy = rect.y0 + hash2(5, i) * (rect.y1 - rect.y0), p = P(wx, wy, .1), a = hash2(i, 9) * 6.28, w = 1.8 + hash2(i, 13) * 1.4;
        poly(x, [{ x: p.x + Math.cos(a) * w, y: p.y + Math.sin(a) * w * .5 }, { x: p.x + Math.cos(a + 1.1) * w * .6, y: p.y + Math.sin(a + 1.1) * w * .3 }, { x: p.x - Math.cos(a) * w, y: p.y - Math.sin(a) * w * .5 }, { x: p.x - Math.cos(a + 1.1) * w * .6, y: p.y - Math.sin(a + 1.1) * w * .3 }], CONFETTI[i % CONFETTI.length]);
        stats.confetti++;
      }
    }
    return { has, SETS, stats, reset, tree, gifts, walls, hat, banner, confetti, bulbAlpha };
  }

  const api = { SETS, has, make, bulbAlpha };
  root.SFOfficeHolidayDraw = api;
  if (typeof module === 'object' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : typeof globalThis !== 'undefined' ? globalThis : this);
