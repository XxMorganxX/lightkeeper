// One scene, alive: builds its still layers once, then draws the sea, the light and the birds.
// The beam is its own layer, and every airborne bird cuts its real shadow out of it, so a bird close
// to the lamp darkens nearly all of it.

import { drawBird } from './birds.js';
import { TAU, clamp, inside, mix, randomFrom, rgba, smooth, trace, vertical } from './brushes.js';
import { firefliesOver, paintFireflies } from './fireflies.js';
import { createFlock, sizeAt } from './flock.js';
import { LIGHT, beamSprite, hazeTile } from './light.js';
import { skyFade } from './lighthouse.js';
import { createSky } from './parallax.js';
import { createPace } from './pace.js';
import { paintWindowSky } from './window_sky.js';
export const SCENE = { width: 232, height: 166 };
/** The part of the world the sidebar shows. A scene's `beyond.area` is the larger part around it. */
export const HOME_AREA = { width: SCENE.width, top: 0, wide: false };
const H = SCENE.height; // The foot of the picture, whatever its area.

export function createShore(canvas, { scene: style, look, choose, seed, still = false, rate = () => 30, onFrame = () => {} }) {
  const { place } = style;
  const {
    lamp: LAMP,
    horizon,
    beam: [BEAM_TOP, BEAM_BOTTOM],
  } = place;
  const c = canvas.getContext('2d');
  const layers = {};
  const memo = {};
  let S = 1;
  let area = HOME_AREA; // How much of the world is in the picture, in picture units.
  let W = area.width;
  let T = area.top;
  let p;
  let L;
  let time = 0;
  let shown = SCENE.width; // How wide the sidebar's part of the picture is,
  let shownTop = HOME_AREA.top; // and where its top is.
  let whole = true; // Whether all of the picture shows, or only the sidebar's part.
  let gaze = { x: 0, y: 0 }; // How far the sky and the mountains are seen moved against the rest.
  let apart = false; // Whether the birds are drawn by paintFlock and not in the picture.
  let drawn = 0;
  let fireflies = [];
  const flock = createFlock(style, randomFrom(seed), choose);
  const layer = () => {
    const n = document.createElement('canvas');
    n.width = canvas.width;
    n.height = canvas.height;
    const x = n.getContext('2d');
    x.scale(S, S);
    x.translate(0, -T);
    return x;
  };
  function grain(x, amount) {
    if (!amount) return;
    const r = randomFrom(3);
    const n = 96;
    const tile = document.createElement('canvas');
    tile.width = tile.height = n;
    const q = tile.getContext('2d');
    const d = q.createImageData(n, n);
    for (let i = 0; i < d.data.length; i += 4) {
      const v = r() < 0.5 ? 0 : 255;
      d.data[i] = d.data[i + 1] = d.data[i + 2] = v;
      d.data[i + 3] = r() * 255 * amount * 2;
    }
    q.putImageData(d, 0, 0);
    x.save();
    x.setTransform(1, 0, 0, 1, 0, 0);
    x.globalCompositeOperation = 'source-atop';
    x.fillStyle = x.createPattern(tile, 'repeat');
    x.fillRect(0, 0, canvas.width, canvas.height);
    x.restore();
  }
  /** More stars, as thick as over the sidebar, for the sky beyond it. */
  function farStars() {
    if (!area.wide) return [];
    const r = randomFrom(88);
    return Array.from({ length: Math.round((W * (horizon - T)) / 1500) }, () => [r() * W, T + r() * (horizon - T - 40)]).filter(([x, y]) => x > SCENE.width || y < 0);
  }
  function build() {
    p = style.palette[look];
    L = { ...LIGHT[look], ...(style.light && style.light[look]) };
    fireflies = firefliesOver([...(place.fireflies || []), ...((area.wide && style.beyond.fireflies) || [])], look);
    const sky = (layers.sky = { base: layer(), ...createSky(area, S) });
    const { base } = sky;
    const b = (layers.back = layer());
    const r = randomFrom(42);
    if (style.fade) {
      base.fillStyle = vertical(base, T + 20, horizon + 2, [
        [0, rgba(p.sky, 0)],
        [1, rgba(p.sky, 0.72)],
      ]);
      base.fillRect(0, T + 20, W, horizon - T - 18);
    }
    if (look === 'night' && style.stars !== false) {
      sky.add({ z: -4.5, left: -1, right: W + 1, bottom: horizon }, (b) => {
        [
          [14, 26],
          [31, 58],
          [92, 16],
          [118, 68],
          [139, 12],
          [174, 20],
          [206, 9],
          [217, 62],
          [25, 82],
          ...farStars(),
        ].forEach(([x, y], i) => {
          b.fillStyle = rgba('#DCE8F6', 0.35 + (i % 3) * 0.2);
          b.beginPath();
          b.arc(x, y, 0.45 + (i % 2) * 0.25, 0, TAU);
          b.fill();
        });
      });
    }
    b.save();
    style.back(b, p, r, S, sky, look, area);
    b.restore();
    if (area.column && style.stars !== false) paintWindowSky(base, sky, { look, area, horizon });
    grain(base, style.grain);
    grain(b, style.grain);
    const f = (layers.front = layer());
    f.save();
    style.front(f, p, r, area, S);
    f.restore();
    const g = (layers.rock = layer());
    g.save();
    style.rock(g, p, r, S, look, area);
    g.restore();
    grain(g, style.grain);
    grain(f, style.grain * 0.6);

    // Form and contact shading: a round tower, and rock that darkens away from the sky.
    f.save();
    f.globalCompositeOperation = 'source-atop';
    const [tl, , br, bl] = place.tower;
    trace(f, place.tower);
    f.save();
    f.clip();
    const round = f.createLinearGradient(bl[0] + 1, 0, br[0] - 1, 0);
    [
      [0, 0.2],
      [0.28, 0],
      [0.55, 0.06],
      [1, 0.42],
    ].forEach(([o, a]) => round.addColorStop(o, rgba(look === 'day' ? '#2B3C5C' : '#071021', a)));
    f.fillStyle = round;
    f.fillRect(bl[0] - 2, tl[1], br[0] - bl[0] + 4, bl[1] - tl[1] + 2);
    f.fillStyle = vertical(f, tl[1], tl[1] + 8, [
      [0, rgba('#0B1526', 0.4)],
      [1, rgba('#0B1526', 0)],
    ]);
    f.fillRect(bl[0] - 2, tl[1], br[0] - bl[0] + 4, 9);
    f.restore();
    f.restore();
    g.save();
    g.globalCompositeOperation = 'source-atop';
    g.fillStyle = vertical(g, 104, H, [
      [0, 'rgba(14,6,16,0)'],
      [1, `rgba(14,6,16,${look === 'day' ? 0.34 : 0.5})`],
    ]);
    g.fillRect(0, 100, W, H - 100);
    g.fillStyle = g.createRadialGradient(0, 0, 0, 0, 0, 26);
    g.fillStyle.addColorStop(0, 'rgba(14,6,16,.5)');
    g.fillStyle.addColorStop(1, 'rgba(14,6,16,0)');
    g.save();
    g.translate(...place.contact);
    g.scale(1, 0.22);
    g.fillRect(-36, -45, 70, 90);
    g.restore();
    g.restore();
    // What the lamp and the window light: each surface's own colour, times the light on it.
    const relight = (from, lights) => {
      const out = layer();
      const x = out;
      const copy = () => {
        x.save();
        x.setTransform(1, 0, 0, 1, 0, 0);
        x.drawImage(from.canvas, 0, 0);
        x.restore();
      };
      copy();
      x.globalCompositeOperation = 'multiply';
      x.fillStyle = L.lamp;
      x.fillRect(0, T, W, H - T);
      x.globalCompositeOperation = 'destination-in';
      copy();
      const mask = layer();
      lights.forEach(([lx, ly, radius, a]) => {
        const q = mask.createRadialGradient(lx, ly, 0, lx, ly, radius);
        q.addColorStop(0, `rgba(0,0,0,${a})`);
        q.addColorStop(0.4, `rgba(0,0,0,${a * 0.42})`);
        q.addColorStop(1, 'rgba(0,0,0,0)');
        mask.fillStyle = q;
        mask.fillRect(0, T, W, H - T);
      });
      x.setTransform(1, 0, 0, 1, 0, 0);
      x.drawImage(mask.canvas, 0, 0);
      return out;
    };
    const peak = layer();
    peak.save();
    trace(peak, area.wide ? style.beyond.peaks : place.peaks);
    peak.clip();
    peak.setTransform(1, 0, 0, 1, 0, 0);
    peak.drawImage(layers.back.canvas, 0, 0);
    peak.restore();
    const [wx, wy] = place.window;
    const [gx, gy] = place.contact;
    layers.litPeak = relight(peak, [[LAMP.x + 92, LAMP.y + 5.5, 46, 0.85], ...(area.wide ? style.beyond.lit : [])]);
    layers.litFront = relight(f, [
      [LAMP.x, LAMP.y + 6.5, 24, 0.8],
      [wx, wy, 9, 0.28],
    ]);
    layers.litRock = relight(g, [
      [gx - 10, gy - 8, 62, 0.75],
      [wx + 2, wy + 7.5, 15, 0.8],
      [LAMP.x + 60, gy + 3, 60, 0.3],
    ]);
    layers.far = null;
    layers.beam = layer();
    layers.mist = layer();
    layers.shafts = beamSprite(canvas.width, canvas.height, S, L, style.shafts, place, area);
    layers.haze ||= hazeTile();
    layers.hazeColour = document.createElement('canvas');
    layers.hazeColour.width = layers.hazeColour.height = 128;
    const h = layers.hazeColour.getContext('2d');
    h.drawImage(layers.haze, 0, 0);
    h.globalCompositeOperation = 'source-in';
    h.fillStyle = L.haze;
    h.fillRect(0, 0, 128, 128);
  }
  // A bird only cuts the beam while it is level with it, neither far behind nor well in front.
  const inBeam = (b) => smooth(0.62, 0.12, Math.abs(b.z));
  const shadowsOf = () => flock.birds.filter((b) => (b.state === 'fly' || b.state === 'dive') && !b.out && b.x > LAMP.x + 2 && inBeam(b) > 0.02);
  const angleTo = (x, y) => Math.atan2(y - LAMP.y, x - LAMP.x + 9);
  const beamAt = (x, y) => {
    if (x < LAMP.x + 4) return 0;
    const u = Math.abs((angleTo(x, y) - (BEAM_TOP + BEAM_BOTTOM) / 2) / ((BEAM_BOTTOM - BEAM_TOP) / 2));
    return smooth(1.25, 0.5, u) * clamp(1.2 - (x - LAMP.x) / 185, 0, 1);
  };
  const motes = (() => {
    const r = randomFrom(31);
    return Array.from({ length: 46 }, () => ({ x: r() * 165, y: r() * 74, k: r(), s: r() * TAU }));
  })();
  const glints = (() => {
    const r = randomFrom(57);
    return Array.from({ length: 44 }, () => ({ x: place.sea.x[0] - 24 + r() * 112, u: r() ** 1.4, s: r() * TAU, k: r() }));
  })();
  function hazeOver(x, tile, scaleX, scaleY, dx, dy, a) {
    x.save();
    x.globalAlpha = a;
    x.scale(scaleX, scaleY);
    const tx = (((dx / scaleX) % 128) + 128) % 128;
    const ty = (((dy / scaleY) % 128) + 128) % 128;
    x.translate(tx - 128, T / scaleY + ty - 128);
    x.fillStyle = x.createPattern(tile, 'repeat');
    x.fillRect(0, 0, W / scaleX + 256, (H - T) / scaleY + 256);
    x.restore();
  }
  /** Birds out beyond the headland, which the rock and the lighthouse pass in front of. */
  const behind = (b) => (b.state === 'fly' || b.state === 'dive') && b.z < -0.12;
  /** One bird, at its place in the picture. The page uses it too, for a bird that is out. */
  function paintBird(x, b) {
    const flying = b.state === 'fly' || b.state === 'dive';
    const k = b.size * 0.1 * sizeAt(b.z);
    const dir = flying ? 1 : Math.sign(b.face) || 1;
    const lx = (LAMP.x - b.x) * dir;
    const ly = LAMP.y - b.y;
    const power =
      clamp(beamAt(b.x, b.y) * 0.75 * inBeam(b) + clamp(1 - Math.hypot(lx, ly) / 60, 0, 1) * 0.45, 0, 0.85) * (look === 'night' ? 1 : 0.6);
    x.save();
    x.translate(b.x, b.y);
    x.scale(k * dir, k);
    // Seen from a little ahead of side-on, which shows the face and both wings.
    drawBird(x, b.species, {
      pose: flying ? 'fly' : b.state,
      yaw: b.yaw + 0.32 * Math.cos(b.yaw),
      pitch: b.pitch,
      roll: b.roll,
      spread: b.spread,
      phase: b.beat,
      effort: b.effort,
      fold: b.fold,
      time: b.clock,
      seed: b.seed,
      night: look === 'night',
      light: { x: lx, y: ly, power, color: L.lamp },
    });
    x.restore();
  }
  const inPicture = (which) =>
    flock.birds.filter((b) => b.state !== 'away' && b.state !== 'under' && !b.out && which(b)).sort((a, b) => a.z - b.z || a.y - b.y);
  function paintBirds(which) {
    if (!apart) inPicture(which).forEach((b) => paintBird(c, b));
  }
  /**
   * The birds alone, over a picture that is changing size: `x` is already set to the picture's
   * units, and `shows(bird)` says how solid each is.
   */
  function paintFlock(x, shows) {
    const paint = (to, b) => {
      to.save();
      to.globalAlpha = shows(b);
      paintBird(to, b);
      to.restore();
    };
    const far = inPicture(behind);
    if (far.length) {
      const sheet = (layers.far ||= layer());
      sheet.clearRect(0, T, W, H - T);
      far.forEach((b) => paint(sheet, b));
      sheet.save();
      sheet.globalCompositeOperation = 'destination-out';
      [layers.front, layers.rock].forEach((l) => sheet.drawImage(l.canvas, 0, T, W, H - T));
      sheet.restore();
      x.drawImage(sheet.canvas, 0, T, W, H - T);
    }
    inPicture((b) => !behind(b)).forEach((b) => paint(x, b));
  }
  /** Only the sidebar's part when no more of it shows, which is far less to draw. */
  function draw() {
    if (whole) return drawAll();
    const sheets = [c, layers.beam, layers.mist, layers.far].filter(Boolean);
    sheets.forEach((x) => {
      x.save();
      x.setTransform(1, 0, 0, 1, 0, 0);
      x.beginPath();
      x.rect(0, Math.floor((shownTop - T) * S), Math.ceil(shown * S), Math.ceil((H - shownTop) * S) + 1);
      x.clip();
      x.setTransform(S, 0, 0, S, 0, -T * S);
    });
    drawAll();
    sheets.forEach((x) => x.restore());
  }
  function drawAll() {
    c.setTransform(1, 0, 0, 1, 0, 0);
    c.clearRect(0, 0, canvas.width, canvas.height);
    c.drawImage(layers.sky.base.canvas, 0, 0);
    layers.sky.draw(c, time, gaze);
    c.drawImage(layers.back.canvas, gaze.x * S, gaze.y * S);
    if (style.skyFade) {
      c.save();
      c.setTransform(S, 0, 0, S, 0, -T * S);
      skyFade(c, T + 4, T + style.skyFade, area);
      c.restore();
    }
    // How much of the lamp a passing bird is hiding, felt by everything the lamp lights.
    const near = flock.birds
      .filter((b) => b.state === 'fly')
      .reduce((v, b) => Math.max(v, clamp(1 - Math.hypot(b.x - LAMP.x, b.y - LAMP.y) / (11 * sizeAt(b.z)), 0, 1) * smooth(-0.25, 0.1, b.z)), 0);
    const lit = 1 - near * 0.8;
    const add = (l, a, x = 0, y = 0) => {
      c.save();
      c.globalCompositeOperation = 'lighter';
      c.globalAlpha = clamp(a, 0, 1);
      c.drawImage(l.canvas, x, y);
      c.restore();
    };
    const breath = 0.95 + 0.05 * Math.sin(time * 0.7);
    add(layers.litPeak, L.spill * lit * breath, gaze.x * S, gaze.y * S);
    // The lit air, thinned by drifting haze, with a soft-edged shadow behind every bird in it.
    const m = layers.beam;
    m.clearRect(0, T, W, H - T);
    m.save();
    m.setTransform(1, 0, 0, 1, 0, 0);
    m.drawImage(layers.shafts, 0, 0);
    m.restore();
    m.globalCompositeOperation = 'destination-out';
    hazeOver(m, layers.haze, 1.1, 0.42, time * 3.2, time * 0.5, 0.24);
    hazeOver(m, layers.haze, 0.5, 0.24, time * 5.4, -time * 0.8, 0.15);
    shadowsOf().forEach((b) => {
      const d = Math.hypot(b.x - LAMP.x + 9, b.y - LAMP.y);
      const a = angleTo(b.x, b.y);
      const half = Math.min(0.5, Math.atan((2.7 * b.size) / d));
      const reach = 150;
      const ox = LAMP.x - 9;
      const g = m.createRadialGradient(ox, LAMP.y, d, ox, LAMP.y, d + reach);
      g.addColorStop(0, 'rgba(0,0,0,1)');
      g.addColorStop(0.3, 'rgba(0,0,0,.5)');
      g.addColorStop(0.75, 'rgba(0,0,0,.12)');
      g.addColorStop(1, 'rgba(0,0,0,0)');
      m.fillStyle = g;
      for (let k = 0; k < 7; k++) {
        // Penumbra: the shadow's sides spread as its middle narrows.
        const q = (k + 1) / 7;
        const at = half * (0.45 + q * 0.6);
        const to = half * (0.12 + q * 1.35);
        m.globalAlpha = 0.26 * inBeam(b);
        m.beginPath();
        m.arc(ox, LAMP.y, d, a - at, a + at);
        m.arc(ox, LAMP.y, d + reach, a + to, a - to, true);
        m.closePath();
        m.fill();
      }
      m.globalAlpha = 1;
    });
    m.globalCompositeOperation = 'source-over';
    c.save();
    c.globalAlpha = lit * breath;
    if (look === 'night') c.globalCompositeOperation = 'screen';
    c.drawImage(m.canvas, 0, 0);
    c.restore();
    // Low mist along the foot of the mountain.
    const v = layers.mist;
    v.clearRect(0, T, W, H - T);
    hazeOver(v, layers.hazeColour, 0.9, 0.2, -time * 1.7, 0, 1);
    v.globalCompositeOperation = 'destination-in';
    v.fillStyle = vertical(v, horizon - 25, horizon + 4, [
      [0, 'rgba(0,0,0,0)'],
      [0.65, 'rgba(0,0,0,1)'],
      [1, 'rgba(0,0,0,0)'],
    ]);
    v.fillRect(0, T, W, H - T);
    v.globalCompositeOperation = 'source-over';
    c.save();
    c.globalAlpha = L.hazeAlpha * (style.mist ?? 1);
    c.drawImage(v.canvas, 0, 0);
    c.restore();
    c.scale(S, S);
    c.translate(0, -T);
    c.save();
    c.beginPath();
    c.rect(0, horizon - 1, W, H);
    c.clip();
    style.sea(c, p, time, S, memo, look, area);
    // The mountain's broken reflection.
    c.lineCap = 'round';
    if (place.reflection)
      for (let i = 0; i < 9; i++) {
        const y = horizon + 2.2 + i * 1.9;
        const w = place.reflection[1] * (1 - i * 0.094) * (0.75 + 0.25 * Math.sin(time * 1.1 + i * 2));
        const x = place.reflection[0] + Math.sin(time * 0.8 + i * 1.4) * (1 + i * 0.35);
        c.strokeStyle = rgba(p.ice, 0.46 - i * 0.042);
        c.lineWidth = 0.7;
        c.beginPath();
        c.moveTo(x - w, y);
        c.lineTo(x + w, y);
        c.stroke();
      }
    // The beam's light broken up on the water.
    c.save();
    if (look === 'night') c.globalCompositeOperation = 'lighter';
    glints.forEach((q) => {
      const tw = Math.sin(time * (1.1 + q.k) + q.s);
      if (tw < 0) return;
      const y = horizon + 2 + q.u * 34;
      const l = 1.5 + q.u * 5 + q.k * 2;
      c.strokeStyle = rgba(look === 'night' ? L.beam : L.core, tw * lit * (look === 'night' ? 0.75 : 0.6) * (1 - q.u * 0.6));
      c.lineWidth = 0.45 + q.u * 0.7;
      c.beginPath();
      c.moveTo(q.x - l / 2, y);
      c.lineTo(q.x + l / 2, y);
      c.stroke();
    });
    c.restore();
    flock.ripples.forEach((r) => {
      if (r.age < 0) return;
      const rx = 1.5 + r.age * 6.5;
      c.strokeStyle = rgba(p.foam, clamp(1 - r.age / 2.4, 0, 1) * 0.9);
      c.lineWidth = 0.65;
      c.beginPath();
      c.ellipse(r.x, r.y, rx, rx * 0.3, 0, 0, TAU);
      c.stroke();
    });
    // Foam that washes up the headland and round the sea stack.
    c.lineJoin = 'round';
    [0, 1].forEach((k) => {
      const w = 2 + 1.5 * Math.sin(time * 0.75 + k * 0.6);
      c.strokeStyle = rgba(p.foam, k ? 0.8 : 0.25);
      c.lineWidth = k ? 1.4 + w * 0.5 : 4 + w * 1.4;
      c.beginPath();
      place.shore.forEach(([x, y], i) => c.lineTo(x + Math.sin(i * 2.1 + time * 0.9) * 0.7, y + 0.4));
      c.stroke();
      // At the sea stack the foam lies flat on the water, in broken arcs.
      const rx = 14.5 + k * -1.2 + w * 0.5;
      c.lineWidth = k ? 1 : 0.6;
      c.strokeStyle = rgba(p.foam, k ? 0.8 : 0.4);
      (area.wide ? [...place.rings, ...style.beyond.rings] : place.rings).forEach(([x, y, wide]) =>
        [
          [0.1, 1.2],
          [1.5, 2.3],
          [2.5, 3.2],
        ].forEach(([from, to]) => {
          c.beginPath();
          c.ellipse(x, y, rx - 14.5 + wide, (rx - 14.5 + wide) * 0.17, 0, from, to);
          c.stroke();
        }),
      );
    });
    c.restore();
    paintBirds(behind);
    c.setTransform(1, 0, 0, 1, 0, 0);
    c.drawImage(layers.front.canvas, 0, 0);
    add(layers.litFront, L.spill * lit);
    c.drawImage(layers.rock.canvas, 0, 0);
    add(layers.litRock, L.spill * lit * breath);
    c.scale(S, S);
    c.translate(0, -T);
    if (style.near) {
      c.save();
      style.near(c, p, time, S, memo, look, area, gaze);
      c.restore();
    }
    // The lens: a hot centre behind glass, then its bloom in three depths.
    const pane = c.createRadialGradient(LAMP.x + 1, LAMP.y, 0, LAMP.x, LAMP.y, 8);
    pane.addColorStop(0, mix(p.metal, '#FFFBEA', 0.3 + lit * 0.7));
    pane.addColorStop(0.4, mix(p.metal, L.lamp, 0.35 + lit * 0.65));
    pane.addColorStop(1, mix(p.metal, L.beam, 0.3 + lit * 0.6));
    c.fillStyle = pane;
    c.fillRect(LAMP.x - 5.5, LAMP.y - 5.1, 11, 9.6);
    c.fillStyle = p.metal;
    c.fillRect(LAMP.x - 2.3, LAMP.y - 5.1, 0.55, 9.6);
    c.fillRect(LAMP.x + 1.8, LAMP.y - 5.1, 0.55, 9.6);
    c.save();
    if (look === 'night') c.globalCompositeOperation = 'screen';
    [
      [9, 0.85, L.core],
      [21, 0.42, L.lamp],
      [46, look === 'night' ? 0.26 : 0.2, L.beam],
    ].forEach(([radius, a, col]) => {
      const g = c.createRadialGradient(LAMP.x, LAMP.y, 0, LAMP.x, LAMP.y, radius);
      g.addColorStop(0, rgba(col, a * lit * breath));
      g.addColorStop(0.35, rgba(col, a * 0.36 * lit));
      g.addColorStop(0.7, rgba(col, a * 0.08 * lit));
      g.addColorStop(1, rgba(col, 0));
      c.fillStyle = g;
      c.fillRect(LAMP.x - radius, LAMP.y - radius, radius * 2, radius * 2);
    });
    // Dust, seen only where the light finds it.
    const dark = shadowsOf().map((b) => [
      angleTo(b.x, b.y),
      Math.atan((3 * b.size) / Math.hypot(b.x - LAMP.x, b.y - LAMP.y)),
      b.x,
      1 - 0.7 * inBeam(b),
    ]);
    motes.forEach((q) => {
      const x = LAMP.x + 6 + ((q.x + time * (0.8 + q.k * 1.6)) % 165);
      const y = LAMP.y - 38.5 + ((q.y + Math.sin(time * 0.4 + q.s) * 3 + 74) % 74);
      let a = beamAt(x, y) * (0.45 + 0.55 * Math.sin(time * (0.7 + q.k) + q.s));
      if (a <= 0.02) return;
      const hid = dark.find(([ang, half, bx]) => x > bx && Math.abs(angleTo(x, y) - ang) < half);
      if (hid) a *= hid[3];
      c.fillStyle = rgba(look === 'night' ? '#FFF6DC' : '#FFFFFF', a * 0.85 * lit);
      c.beginPath();
      c.arc(x, y, 0.22 + q.k * 0.42, 0, TAU);
      c.fill();
    });
    c.restore();
    paintFireflies(c, fireflies, time);
    paintBirds((b) => !behind(b));
    if (style.air) {
      c.save();
      style.air(c, p, time, S, memo, look, area);
      c.restore();
    }
    c.fillStyle = p.foam;
    flock.drops.forEach((d) => {
      c.beginPath();
      c.arc(d.x, d.y, 0.6, 0, TAU);
      c.fill();
    });
  }
  function advance(seconds) {
    let left = seconds;
    while (left > 0) {
      const dt = Math.min(1 / 30, left);
      time += dt;
      flock.step(dt);
      left -= dt;
    }
  }
  // A bird out over the page covers more ground between frames, so it gets more of them.
  const pace = createPace({
    rate: () => (flock.birds.some((b) => b.out) ? 60 : rate()),
    step(passed) {
      const seconds = Math.min(0.25, passed);
      advance(seconds);
      const now = performance.now();
      if (now - drawn >= 30) {
        drawn = now;
        draw();
      }
      onFrame(seconds);
    },
  });
  function start() {
    if (!still) pace.start();
  }
  /**
   * `width` draws for a size the canvas is still growing to, so it is sharp on the way. `shown` is
   * how much of the world to draw: more of it, not the same part larger.
   */
  function resize(width, shown = HOME_AREA) {
    const ratio = Math.min(3, window.devicePixelRatio || 1);
    const box = width || canvas.clientWidth || SCENE.width;
    const w = Math.round(box * ratio);
    if (canvas.width === w && area.width === shown.width && area.top === shown.top && layers.back) return;
    area = shown;
    W = area.width;
    T = area.top;
    flock.roam(W);
    Object.keys(memo).forEach((key) => delete memo[key]); // Waves and rain are spread over the area.
    canvas.width = w;
    canvas.height = Math.round((w * (H - T)) / W);
    S = w / W;
    build();
    draw();
  }
  resize();
  return {
    start,
    stop: pace.stop,
    resize,
    advance,
    draw,
    paintBird,
    paintFlock,
    /** Show all of the picture, or only the sidebar's part, `width` wide and from `top` down. The birds keep to what shows. */
    showWhole(on, width = SCENE.width, top = HOME_AREA.top) {
      whole = on;
      shown = width;
      shownTop = top;
      flock.roam(on ? W : shown);
    },
    /** Seen from a little to one side, what is far away moves against the rest. In picture units. */
    lookFrom(x, y) {
      gaze = { x, y };
    },
    setBirdsApart(on) {
      apart = on;
    },
    recall: flock.recall,
    roam: flock.roam, // For when less of the picture shows than was drawn.
    birds: flock.birds,
    sendOut: flock.sendOut,
    lamp: LAMP,
    /** A tap on open water: a bird goes for that spot. Elsewhere the perched birds take off. */
    poke(x, y) {
      if (y > horizon + 4 && !place.land.some((l) => inside(l, x, y))) {
        flock.ripples.push({ x, y, age: 0 });
        flock.ask('dive', [x, y]);
      } else
        flock.birds.forEach((b) => {
          if (b.state === 'perch' && Math.hypot(b.x - x, b.y - y) < 30) b.wait = 0;
        });
    },
  };
}
