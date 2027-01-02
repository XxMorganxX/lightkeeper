// Needs attention with nothing on it: low tide, and a bird's way across the flats. When the list has just
// emptied, a bank of fog lifts off the basalt. The picture is painted once; only the fog's layer is moved.
import { brush, hexRgb, ink, mix, randomFrom, rgba, smooth, trace, vertical } from './shore/brushes.js';
import { makeBillow, makeMist, tiled } from './shore/billow.js';
import { skyDisc } from './shore/beyond.js';
import { drawBird } from './shore/birds.js';
import { storm } from './shore/storm.js';
import { el } from './dom.js';
import { stillPicture } from './picture.js';

const W = 900, H = 400;
let mist, cloud;
function layer(width, height) {
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  return canvas.getContext('2d');
}

function beach(look, k) {
  mist ||= makeMist(52);
  cloud ||= makeBillow(13);
  // Drawn in 900 by 400, on k device pixels to each.
  const c = layer(Math.round(W * k), Math.round(H * k));
  const wide = c.canvas.width, high = c.canvas.height;
  c.scale(k, k);
  const p = storm.palette[look], night = look === 'night', rand = randomFrom(850);
  const sand = night ? '#758a99' : '#e3d4bd', shadow = night ? '#0a1623' : '#273746';
  function cut(colour, path) {
    c.fillStyle = colour;
    c.fill(new Path2D(path));
  }
  c.fillStyle = vertical(c, 0, 150, [[0, p.high], [.64, p.sky], [1, mix(p.low, p.foam, .46)]]);
  c.fillRect(0, 0, W, 151);
  skyDisc(c, 165, 83, 26, look, { face: night ? p.white : '#fffbed', glow: p.ice });
  cut(rgba(p.cloud, .35), 'M500 152L580 138 599 128 624 127 679 99 691 100 708 88 751 101 770 95 801 112 900 112V152Z');
  cut(rgba(p.cloud, .5), 'M645 152L673 144 704 141 728 126 740 125 785 101 798 104 838 84 863 82 900 65V152Z');
  cut(rgba(p.low, .6), 'M541 139Q607 124 690 130T890 112L900 143 779 137 697 143Z');
  const sky = c.getImageData(0, 0, wide, Math.round(150 * k)), ice = hexRgb(p.ice);
  for (let row = 0, i = 0; row < sky.height; row++) for (let col = 0; col < wide; col++, i += 4) {
    const x = col / k, y = row / k;
    const bank = tiled(cloud, x * .25, y * .81) + .38 * tiled(mist, x * .24, y * 1.35);
    const haze = smooth(.69, 1.15, bank) * (night ? .4 : .67);
    for (let k = 0; k < 3; k++) sky.data[i+k] += (ice[k] - sky.data[i+k]) * haze;
  }
  c.putImageData(sky, 0, 0);

  // Fine bright crests in the distance, then a single wider swash peeling back from the sand.
  c.fillStyle = vertical(c, 150, H, [[0, p.sea[1]], [.22, p.sea[3]], [.6, sand], [1, p.shade]]);
  c.fillRect(0, 150, W, H - 150);
  for (let i = 0; i < 600; i++) {
    const x = rand() * W, y = 151 + rand() * 49;
    c.fillStyle = rgba(Math.abs(x - 165) < rand() * 55 ? p.white : i % 3 ? p.foam : p.sea[4], rand() * .6);
    c.fillRect(x, y, 2 + rand() * 27, rand() * 1.8);
  }
  cut(rgba(p.foam, .83), 'M0 190Q64 164 180 187T429 181Q475 166 551 180T680 178Q712 170 762 179T900 171V223H0Z');
  cut(vertical(c, 180, 390, [[0, p.sea[0]], [.31, mix(p.ice, sand, .54)], [.82, sand], [1, mix(p.shade, sand, .6)]]),
    'M0 197Q75 168 158 190T429 185Q484 171 551 183T680 182Q718 174 762 183T900 178V400H0Z');
  cut(rgba(p.foam, .68), 'M0 217Q133 201 257 204T499 199C462 208 363 212 312 211Q175 204 0 226Z');
  cut(rgba(p.sea[1], .48), 'M0 255C144 215 298 213 451 218Q522 220 638 206C544 232 371 226 348 244Q336 252 544 248C435 271 233 254 177 282Q161 297 291 299L0 335Z');
  cut(rgba(p.sea[0], .55), 'M900 267C832 291 753 277 713 296Q707 301 803 304L601 331Q739 310 900 320Z');
  for (let i = 0; i < 1600; i++) {
    c.fillStyle = rgba(i % 3 ? p.white : p.sea[3], rand() * .38);
    c.fillRect(rand() * W, 195 + rand() * 180, 1 + rand() ** 4 * 41, .4 + rand());
  }

  // Each stack has a lit left face, a broken ridge, and a dark wet band at the foot.
  function stack(points, face, ridge, fold) {
    const [left, foot] = points[0], right = points.at(-1)[0], top = Math.min(...points.map(a => a[1]));
    c.save();
    c.translate(left, foot - 3);
    c.scale((right - left) / 100, 1);
    cut(rgba(shadow, .46), 'M0 0L55 -4 98 -3 145 8 121 9 132 13 87 12 92 18 33 9Z');
    cut(rgba(shadow, .26), 'M2 0L97 0 85 12 93 15 74 19 76 28 44 30 40 36 26 28 34 23 12 20 20 15Z');
    c.restore();
    trace(c, points);
    c.fillStyle = vertical(c, top, foot, [[0, p.roof], [.68, p.metal], [1, shadow]]);
    c.fill();
    c.save();
    c.clip();
    cut(mix(p.shade, p.wall, .45), face);
    cut(mix(p.roof, p.shade, .36), fold);
    cut(mix(p.wall, p.foam, .56), ridge);
    c.fillStyle = rgba(shadow, .5);
    c.fillRect(left, foot - 22, right - left, 40);
    brush(c, points, rand, { count: 1200, length: 19, width: 2.2, angle: () => -1.28,
      pick: () => rand() < .53 ? p.cloud : shadow, alpha: .29 });
    for (let i = 0; i < 125; i++) {
      const x = left + rand() * (right - left), y = foot - rand() * 28;
      c.fillStyle = rgba(p.ice, rand() * .7);
      c.fillRect(x, y + 4 * Math.sin(x * .2), rand() * 3, rand() * 2);
    }
    c.restore();
    ink(c, points.slice(0, 6), rgba(p.foam, .79), 1.5, rand);
    ink(c, [[left - 22, foot], [left + 7, foot + 3], [right + 38, foot + 5]], rgba(p.foam, .68), 1.4, rand);
  }
  stack([[367,217],[407,176],[419,148],[442,132],[452,110],[482,115],[498,147],[496,163],[520,187],[542,214]],
    'M376 224L463 109 432 182 414 183 406 206Z', 'M411 159L458 95 495 119 453 121Z', 'M470 111L478 149 462 172 441 209 444 163Z');
  stack([[212,235],[235,207],[247,167],[271,150],[279,99],[322,76],[351,81],[368,115],[372,159],[393,167],[420,216],[441,230]],
    'M201 240L262 66 321 72 302 139 280 154 274 186 253 193 241 221Z', 'M247 118L269 70 353 74 336 91 305 94 299 121 284 125 266 177Z',
    'M335 90L321 154 307 161 285 215 317 185 326 188 333 151 356 133 341 126 353 81Z M382 159L389 192 409 214Z');
  stack([[110,254],[137,223],[151,219],[170,157],[198,122],[229,119],[251,150],[251,185],[276,205],[284,233],[307,251]],
    'M99 260L164 110 226 111 185 177 173 217 154 229 144 250Z', 'M139 176L207 99 240 119 207 136 193 163 185 158Z',
    'M210 134L225 131 217 181 198 201 199 221 172 249 194 190Z M252 190L273 222 245 211Z');
  for (const [x, y, w] of [[122,274,25],[308,264,37],[331,259,22],[462,242,20],[739,301,29],[762,297,16],[202,320,14]]) {
    c.save();
    c.translate(x, y);
    c.scale(w / 20, w / 20);
    cut(rgba(shadow, .38), 'M0 0L17 -1 33 3 8 3Z');
    cut(p.metal, 'M0 0L4 -5 11 -8 17 -5 20 0Z');
    cut(p.shade, 'M0 0L4 -5 11 -8 14 -6 7 -4Z');
    c.restore();
  }

  // A staggered trail of impressions. The raised lip catches the light on the far side.
  const track = new Path2D('M-3 7L-14 -9Q-5 -2 0 -16Q4 -3 14 -9L3 7Q2 10 0 12Q-2 11 -3 7Z');
  const steps = [[229,361],[272,331],[329,335],[376,308],[433,315],[479,293],[529,297],[569,273],[613,270],[638,247],[672,241]];
  steps.forEach(([x, y], i) => {
    const s = 1.28 - .064 * i;
    for (const depth of [2, 0]) {
      c.save();
      c.translate(x + depth * .4, y + depth);
      c.scale(s, .74 * s);
      c.rotate(1.18 + .32 * Math.sin(i * .46) + (i % 2 ? .18 : -.18));
      c.fillStyle = depth ? rgba(p.foam, .74) : rgba(shadow, .82);
      c.fill(track);
      if (!depth) cut(rgba(sand, .35), 'M-8 -3L-2 5 0 -8 1 4 7 -2 0 8Z');
      c.restore();
    }
  });
  cut(rgba(shadow, .42), 'M677 224Q702 219 722 223L773 231 743 232Z');
  c.save();
  c.translate(706, 224);
  c.scale(.87, .87);
  drawBird(c, 'snowdown', { pose: 'perch', night, seed: .2 });
  c.restore();

  // Pigment and a dry, torn edge. The fog is painted separately at half resolution.
  const art = c.getImageData(0, 0, wide, high), d = art.data;
  for (let row = 0, i = 0; row < high; row++) for (let col = 0; col < wide; col++, i += 4) {
    const x = col / k, y = row / k;
    const wash = tiled(mist, x * .24, y * 1.35) - .5, grain = (rand() - .5) * 29;
    const edge = Math.abs((x - 450) / 448) ** 3 + Math.abs((y - 200) / 198) ** 3;
    d[i + 3] *= smooth(0, .38, 1 - edge + wash * .25 + grain * .004) * smooth(0, 12, Math.min(x, y, W-x, H-y));
    for (let k = 0; k < 3; k++) d[i+k] += grain + wash * 14;
  }
  c.putImageData(art, 0, 0);
  const fog = layer(500, 250), img = fog.createImageData(500, 250);
  const base = hexRgb(getComputedStyle(document.documentElement).getPropertyValue('--canvas').trim());
  const pale = hexRgb(night ? '#8199ad' : mix(p.sky, p.ice, .48));
  for (let y = 0, i = 0; y < 500; y += 2) for (let x = 0; x < 1000; x += 2, i += 4) {
    const bank = tiled(cloud, x * .24, y * .62), wisp = tiled(mist, x * .37, y * .98);
    const fade = smooth(339, 174, y) * (.15 + bank * .56 + wisp * .29);
    img.data[i+3] = 255 * smooth(131, 180, y + (bank - .5) * 63 + (wisp - .5) * 25);
    for (let k = 0; k < 3; k++) img.data[i+k] = base[k] + (pale[k] - base[k]) * fade;
  }
  fog.putImageData(img, 0, 0);
  return { shore: c.canvas, bank: fog.canvas };
}

function picture() {
  const bank = document.createElement('canvas');
  bank.className = 'low-tide-bank';
  bank.setAttribute('aria-hidden', 'true');
  const shore = stillPicture('low-tide-shore', (canvas, look) => {
    const layers = beach(look, Math.min(2, globalThis.devicePixelRatio || 1));
    for (const each of [canvas, bank]) Object.assign(each, { width: layers.shore.width, height: layers.shore.height });
    canvas.getContext('2d').drawImage(layers.shore, 0, 0);
    // The fog lies on the shore only, not on the paper's torn edge.
    const c = bank.getContext('2d');
    const w = bank.width / W;
    c.drawImage(layers.bank, -75 * w, 0, 1000 * w, 500 * w);
    c.globalCompositeOperation = 'destination-in';
    c.drawImage(layers.shore, 0, 0);
  });
  return el('div', { class: 'low-tide-picture' }, shore, bank);
}

/**
 * The one section Needs attention shows when it is empty. The same node each time, so a redraw leaves the
 * fog where it is.
 * @param {() => void} lifted Called once the fog is gone.
 */
export function createLowTide(lifted) {
  let parts = null;
  function build() {
    const link = el('a', { href: '#today' });
    const words = el('div', { class: 'low-tide-words' },
      el('h2', { 'aria-live': 'polite', text: 'Nothing needs your attention' }),
      el('p', { class: 'quiet', text: 'Runs that fail for a passing reason are tried again by themselves.' }), link);
    const section = el('section', { class: 'low-tide', dataset: { key: 'attention-none' }, on: { animationend: lifted } }, picture(), words);
    return { section, link };
  }
  /** `waiting` is what Today says waits there, such as "3 run requests", or "". */
  return ({ lifting, waiting }) => {
    parts ||= build();
    parts.link.textContent = `View ${waiting || 'Today'} →`;
    if (lifting) parts.section.setAttribute('data-lifting', '');
    else parts.section.removeAttribute('data-lifting');
    return parts.section;
  };
}
