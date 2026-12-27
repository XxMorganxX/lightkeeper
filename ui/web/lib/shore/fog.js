// The scene over the page. It rolls out of its place like a fog bank and goes
// back the same way: a bank of round, lit cloud (billow.js) sweeps towards the sidebar.
// It moves as a fluid does (fluid.js). The pointer wipes holes in it, which close again. Only drawing: it never takes a click.
import { makeBillow, makeMist, tiled } from './billow.js';
import { hexRgb, smooth } from './brushes.js';
import { createFluid, sample } from './fluid.js';
import { LIGHT } from './light.js';
import { createWorn } from './worn.js';

// Small, then stretched: fog has no sharp edges. Over the page the box is wide, in the sidebar it is tall.
const GRIDS = {
  page: { mask: { width: 168, height: 120 }, flow: { columns: 56, rows: 40 } },
  column: { mask: { width: 60, height: 240 }, flow: { columns: 20, rows: 80 } },
};
const COLUMN_EDGE = 400; // In the taller box the edge of the fog is as deep as in one this high, in pixels.
const PUFFS = 0.46; // Points of the billow for each pixel: the largest puffs are some 55 pixels across.
const PUFFS_BEND = 0.3; // How much of the flow a puff follows. With all of it they stretch into silk.
const SOLID = 0.8; // How thick the fog must be to hide what is under it.
const BANK = 1.6; // And how far in the cloud has thinned out to show the scene.
const VEIL = { day: 0.62, night: 0.74 }; // The most the mist hides of the picture, in the middle of a bank. White hides more.
const THIN = 0.22; // How much of the mist stays over the picture once the front of the fog has gone on.
const GAPS = 0.42; // How much mist there must be before it shows: more leaves wider gaps between banks.
const ALONE = 0.7; // How much of what is around a piece of fog must be gone for it to fade.
const BULGE = 50; // Pixels between how far the highest and the lowest puffs reach into a hole.
const SWELL_SECONDS = 0.11; // The banks follow the stroke a little after the centre opens.
const PUSH_ASIDE = 0.35; // How far the puffs roll away from the stroke, in brush radii.
const GLOW = 0.75; // How much the lamp colours the fog right beside it.
const HOLE_EDGE = 0.55; // How far wiped a place must be to be clear.
const BANKS = { thin: 0.7, thick: 12, from: 0.45, ragged: 0.35 }; // The fog is thin beside a hole and thickens ever faster away from it, with no line where that starts. Its puffs make it ragged.
const BRUSH = 1.3; // The brush, for the width that `wipePixels` asks to be clear: its rim only thins the fog.
const LET_GO = 420; // Pixels a second: how fast the last of it goes, outward from the pointer that cleared the rest.
const CLOUD = Object.fromEntries(Object.entries(LIGHT).map(([look, { cloud }]) => [look, Object.fromEntries(Object.entries(cloud).map(([part, colour]) => [part, hexRgb(colour)]))]));
const OUT_RATE = 2.4; // How fast the edge closes on where it is going, per second.
const BACK_RATE = 2.3;
const LEAST_SPEED = 0.3;
const TURN_SECONDS = 0.3; // How long it takes to get going when it is sent back.
const FADE_SECONDS = 4; // How long it takes to appear when the scene grows by itself.
const CALM_SECONDS = 1 / 16; // With nothing stirring, the fog is worked out only this often.
const HOLES_DRIFT = 0.1; // How readily what was wiped goes along with the fog. Hardly: what someone cleared to see must stay clear.
const SEEN = 0.4; // How solid the scene is somewhere for that place to count as covered.

/** With `inColumn` the fog rises through the sidebar and is as wide as it from the start. */
export function createFog(container, { wipePixels, inColumn = false }) {
  const { mask: MASK, flow: FLOW } = GRIDS[inColumn ? 'column' : 'page'];
  const canvas = document.createElement('canvas');
  canvas.className = 'shore-fog';
  canvas.setAttribute('aria-hidden', 'true');
  const c = canvas.getContext('2d');
  const sheet = (width, height) => {
    const n = document.createElement('canvas');
    n.width = width;
    n.height = height;
    return n.getContext('2d', { willReadFrequently: true });
  };
  const mask = sheet(MASK.width, MASK.height);
  const maskData = mask.createImageData(MASK.width, MASK.height);
  const bank = sheet(MASK.width, MASK.height);
  const bankData = bank.createImageData(MASK.width, MASK.height);
  const [thick, rims, relief, piled, veil, shone] = Array.from({ length: 6 }, () => new Float32Array(MASK.width * MASK.height));
  const row = new Float32Array(MASK.width); // For soften to work with.
  const COARSE = { width: MASK.width / 4, height: MASK.height / 4 };
  const [banks, swell, inwardX, inwardY] = Array.from({ length: 4 }, () => new Float32Array(COARSE.width * COARSE.height)); // The last two point into the holes.
  const corner = Float32Array.from({ length: MASK.width * MASK.height }, (_, k) => (inColumn ? 0 : (((k % MASK.width) + 0.5) / MASK.width) ** 4) + (1 - (Math.floor(k / MASK.width) + 0.5) / MASK.height) ** 4).map((v) => v ** 0.25); // How far out each place is.
  let [pile, spare] = Array.from({ length: 2 }, () => new Float32Array(COARSE.width * COARSE.height));
  let billow = null;
  let mist = null;
  let litFrom = {}; // The lamp that `shone` was worked out for.
  let time = 0;
  let reach = 0; // 0 in the sidebar, 1 all the way out.
  let out = false;
  let leaving = 0; // Seconds since it was sent back.
  let from = null; // Where the pointer was when it had cleared enough.
  let rest = 1; // How far out it is to stop: part of the way while the scene grows by itself.
  let presence = 1; // How much of it has faded in.
  let homeShare = 1; // How much of the full width the sidebar covers.
  let homeHeight = 1;
  let size = null; // The whole box, in window pixels.
  let wiped = 0; // How much of what covers the page is wiped away, from 0 to 1.
  let owed = 0; // Time the fog has not been moved on for yet.
  const fluid = createFluid({ radius: wipePixels * 1.3, ...FLOW });
  const worn = createWorn({ columns: MASK.width, rows: MASK.height, radius: wipePixels * BRUSH });

  /** How much of the way out covers the sidebar's own part and nothing else. */
  const startShare = () => (inColumn ? homeHeight : homeShare);
  /** How far out the front is. The sidebar fills to the very top; over the page it stops short, so as to have no straight edge. */
  const frontAt = (share) => share * (inColumn ? 1.08 + share * 0.2 : 1.08 - share * 0.17);

  /** Over the picture lies mist, in long banks at two depths. It is thickest low down, over the water. */
  function layMist() {
    const { width, height } = COARSE;
    const there = smooth(0, 0.3, reach);
    const front = frontAt(reach);
    const trail = 0.08 + reach * 0.42; // How far behind the front the picture comes clear.
    for (let j = 0, k = 0; j < height; j++)
      for (let i = 0; i < width; i++, k++) {
        const across = ((i + 0.5) / width) * fluid.columns - 0.5;
        const down = ((j + 0.5) / height) * fluid.rows - 0.5;
        const u = (((i + 0.5) / width) * size.width - sample(fluid.bentX, fluid.columns, fluid.rows, across, down) * PUFFS_BEND) * PUFFS;
        const v = (((j + 0.5) / height) * size.height - sample(fluid.bentY, fluid.columns, fluid.rows, across, down) * PUFFS_BEND) * PUFFS;
        const amount = tiled(mist, u * 0.3 + time * 1.3, v * 0.75 + time * 0.1) * 0.6 + tiled(mist, u * 0.52 - time * 0.7 + 70, v * 1.15 + 23) * 0.4;
        const low = 1 - Math.abs(1 - (j + 0.5) / height - 0.24) * 1.5;
        const behind = front - corner[(j * 4 + 2) * MASK.width + i * 4 + 2];
        const heavy = smooth(trail, 0, behind);
        banks[k] = smooth(GAPS, GAPS + 0.42, amount + low * 0.2 - 0.04 + heavy * 0.2) * (THIN + (1 - THIN) * heavy) * there;
      }
  }

  /** What was wiped away piles up around the holes: the holes, spread wide and soft. */
  function pileUp(seconds) {
    const { width, height } = COARSE;
    const follow = 1 - Math.exp(-seconds / SWELL_SECONDS);
    const aspect = (size.width / width) / (size.height / height);
    for (let j = 0, k = 0; j < height; j++)
      for (let i = 0; i < width; i++, k++) {
        const at = (j * 4 + 1) * MASK.width + i * 4 + 1;
        const swept = Math.min(1, (worn.cells[at] + worn.cells[at + 2] + worn.cells[at + MASK.width * 2] + worn.cells[at + MASK.width * 2 + 2]) / 4);
        swell[k] += (swept - swell[k]) * follow;
        pile[k] = swell[k];
      }
    for (let round = 0; round < 5; round++) {
      for (let j = 0, k = 0; j < height; j++)
        for (let i = 0; i < width; i++, k++)
          spare[k] = (pile[k] * 2 + pile[i ? k - 1 : k] + pile[i < width - 1 ? k + 1 : k] + pile[j ? k - width : k] + pile[j < height - 1 ? k + width : k]) / 6;
      [pile, spare] = [spare, pile];
    }
    for (let j = 0, k = 0; j < height; j++)
      for (let i = 0; i < width; i++, k++) {
        const x = pile[i < width - 1 ? k + 1 : k] - pile[i ? k - 1 : k];
        const y = (pile[j < height - 1 ? k + width : k] - pile[j ? k - width : k]) * aspect;
        const slope = Math.sqrt(x * x + y * y) + 0.12;
        inwardX[k] = x / slope;
        inwardY[k] = y / slope;
      }
  }

  /** Each place with a share of its neighbours, `rounds` times over. Across and then down, which is less work. */
  function soften(values, rounds) {
    const { width, height } = MASK;
    for (let round = 0; round < rounds; round++) {
      for (let j = 0, k = 0; j < height; j++) {
        let before = values[k];
        for (let i = 0; i < width - 1; i++, k++) {
          const here = values[k];
          values[k] = (before + here * 2 + values[k + 1]) / 4;
          before = here;
        }
        values[k] = (before + values[k] * 3) / 4;
        k++;
      }
      row.set(values.subarray(0, width));
      for (let j = 0, k = 0; j < height; j++) {
        const below = j < height - 1 ? width : 0;
        for (let i = 0; i < width; i++, k++) {
          const here = values[k];
          values[k] = (row[i] + here * 2 + values[k + below]) / 4;
          row[i] = here;
        }
      }
    }
  }

  /** How much of the lamp's light reaches each place: a halo, and the beam going out from it. */
  function shine({ x: lampX, y: lampY, beam: [from, to] }) {
    const middle = (from + to) / 2;
    const half = (to - from) / 2;
    for (let j = 0, k = 0; j < MASK.height; j++)
      for (let i = 0; i < MASK.width; i++, k++) {
        const dx = ((i + 0.5) / MASK.width) * size.width - lampX;
        const dy = ((j + 0.5) / MASK.height) * size.height - lampY;
        const away = Math.sqrt(dx * dx + dy * dy);
        const off = dx > 0 ? (Math.atan2(dy, dx) - middle) / half : 9;
        shone[k] = Math.max(Math.exp(-away / 34), (Math.exp(-off * off * 1.4) * smooth(0, 30, away)) / (1 + (away / 190) ** 2));
      }
  }

  /** How thick the fog is everywhere: 0 at its edge, 1 where it is whole, and more further in. */
  function heap(seconds) {
    const moving = smooth(1, 0.86, reach / rest); // Calm where it stops, so slow growth is not a storm.
    const soft = (0.2 + moving * 0.12) * (inColumn ? Math.min(1, COLUMN_EDGE / size.height) : 1);
    const front = frontAt(reach);
    const puffed = 1.5 + moving * 0.5;
    const holed = worn.any();
    if (holed) pileUp(seconds);
    else swell.fill(0);
    layMist();
    const { columns, rows, bentX: allX, bentY: allY } = fluid;
    let covered = 0;
    let open = 0;
    for (let j = 0, k = 0; j < MASK.height; j++)
      for (let i = 0; i < MASK.width; i++, k++) {
        const x = (i + 0.5) / MASK.width;
        const y = 1 - (j + 0.5) / MASK.height; // Up from the bottom left, where the fog comes from.
        // The fog here hung somewhere else before the flow brought it.
        const across = ((i + 0.5) * columns) / MASK.width - 0.5;
        const down = ((j + 0.5) * rows) / MASK.height - 0.5;
        const bentX = sample(allX, columns, rows, across, down) / size.width;
        const bentY = sample(allY, columns, rows, across, down) / size.height;
        const ci = (i + 0.5) / 4 - 0.5;
        const cj = (j + 0.5) / 4 - 0.5;
        const around = holed ? sample(pile, COARSE.width, COARSE.height, ci, cj) : 0;
        const inX = around > 0.02 ? sample(inwardX, COARSE.width, COARSE.height, ci, cj) : 0;
        const inY = around > 0.02 ? sample(inwardY, COARSE.width, COARSE.height, ci, cj) : 0;
        // Sample toward the gap so the puffs roll out on both sides and drift back as it closes.
        const aside = smooth(0.02, 0.55, around) * wipePixels * PUSH_ASIDE;
        const u = ((x - bentX * PUFFS_BEND) * size.width + inX * aside) * PUFFS;
        const v = ((1 - y - bentY * PUFFS_BEND) * size.height + inY * aside) * PUFFS;
        const puff = tiled(billow, u + time * 1.1, v + time * 0.5) * 0.68 + tiled(billow, u * 1.9 - time * 0.9 + 31, v * 1.9 + time * 2.2 + 57) * 0.32;
        const fromX = inColumn ? 0 : Math.max(0, x - bentX) ** 2;
        const fromY = Math.max(0, y + bentY) ** 2;
        const far = Math.sqrt(Math.sqrt(fromX * fromX + fromY * fromY));
        const heaped = (puff - 0.5) * puffed * Math.min(1, reach * 3);
        const whole = (front - far) / soft + heaped + 0.2;
        let held = whole;
        if (around > 0.02) {
          // The flow squeezes the edge of a hole to a line. Each puff there moves it in or out.
          const bulge = (smooth(0.25, 0.75, puff) - 0.5) * BULGE;
          const gone = sample(worn.cells, MASK.width, MASK.height, i - (inX * bulge * MASK.width) / size.width, j - (inY * bulge * MASK.height) / size.height) * 0.6 + around * 0.6;
          held = Math.min(whole, (HOLE_EDGE + (puff - 0.5) * BANKS.ragged - gone) * BANKS.thin + Math.max(0, BANKS.from - gone) ** 2 * BANKS.thick);
        }
        // Only wisps surrounded by the stroke fade. A bank across the gap keeps drifting.
        const left = held - smooth(ALONE, ALONE + 0.25, around - heaped * 0.12) * 2;
        const foot = Math.max(smooth(0, 0.1, y - puff * 0.06), smooth(homeShare, homeShare * 0.94, x)); // Out over the page it has no hard floor.
        const rim = inColumn ? 1 : foot * smooth(1, 0.9, corner[k] + puff * 0.05); // Nor a straight edge anywhere.
        if ((x > homeShare || y > homeHeight) && smooth(0, SOLID, whole) * rim > SEEN) {
          covered += 1;
          if (left < SOLID / 2 && left < whole - 0.2) open += 1; // Thin fog that no one touched is not a hole.
        }
        thick[k] = rim <= 0 || left < -0.6 ? -0.6 : left > 2 ? 2 : left;
        veil[k] = sample(banks, COARSE.width, COARSE.height, ci, cj);
        piled[k] = Math.min(1, around * 3.2);
        rims[k] = rim;
        // What the light falls on: puffs, on a body that rounds off towards its edge.
        const body = left < 0 ? 0 : left > 1.4 ? 1 : 1 - (1 - left / 1.4) ** 2;
        relief[k] = puff * 0.9 + body * (0.45 - piled[k] * 0.25); // Less so round a hole, or its wall looks like a tube.
      }
    soften(thick, 2); // The grid is coarse, and a steep edge on it would show as steps.
    soften(relief, 3); // Light goes round small bumps and into the creases.
    wiped = covered ? open / covered : 0;
    return moving;
  }

  /** Going back, it thins to nothing by the time it is over the shore's usual place, whose own picture is there. */
  const lasting = () => (out ? 1 : smooth(startShare() * 0.55, startShare() * 1.6, reach));

  /** The picture shows where the fog is, behind a bank of cloud that is thickest along the edge. */
  function shape(seconds, look, lamp) {
    const moving = heap(seconds);
    const lasts = lasting();
    const { lit, shade, lamp: warm, mist: pale } = CLOUD[look];
    if (lamp.x !== litFrom.x || lamp.y !== litFrom.y) shine((litFrom = lamp));
    const strength = (look === 'night' ? 0.8 : 0.94) * (0.72 + moving * 0.28);
    const { width: across, height: down } = MASK;
    for (let j = 0, k = 0; j < down; j++)
      for (let i = 0; i < across; i++, k++) {
        const deep = thick[k];
        const m = k * 4;
        if (deep <= 0 || rims[k] <= 0) {
          maskData.data[m + 3] = bankData.data[m + 3] = 0;
          continue;
        }
        const solid = smooth(0, SOLID, deep) * rims[k] * lasts;
        maskData.data[m + 3] = 255 * solid;
        const cloud = solid * Math.max(smooth(BANK, 0.45, deep), smooth(0.12, 0.8, piled[k] * 0.9 + (relief[k] - 0.8) * 0.9)) * strength;
        const over = solid * veil[k] * VEIL[look] * (1 - cloud); // Mist, seen where there is no cloud before it.
        const all = cloud + over;
        bankData.data[m + 3] = 255 * all;
        if (all <= 0) continue;
        // Lit from above and from the lamp's side; the far side of each puff is in its own shade.
        const slopeX = relief[i < across - 2 ? k + 2 : k] - relief[i > 1 ? k - 2 : k];
        const slopeY = relief[j < down - 2 ? k + across * 2 : k] - relief[j > 1 ? k - across * 2 : k];
        const light = smooth(-0.1, 1.1, 0.12 + relief[k] * 0.55 + slopeX * 0.8 + slopeY * 1.5);
        const glow = shone[k] * GLOW;
        for (let channel = 0; channel < 3; channel++) {
          const colour = ((shade[channel] + (lit[channel] - shade[channel]) * light) * cloud + pale[channel] * over) / all;
          bankData.data[m + channel] = colour + (warm[channel] - colour) * glow;
        }
      }
    mask.putImageData(maskData, 0, 0);
    bank.putImageData(bankData, 0, 0);
  }

  function draw(pictures, paintOver) {
    const { width, height } = canvas;
    c.globalCompositeOperation = 'source-over';
    c.clearRect(0, 0, width, height);
    c.imageSmoothingQuality = 'high'; // The fog is stretched some eight times: anything less shows its grid.
    c.fillStyle = getComputedStyle(container).getPropertyValue('--side');
    c.fillRect(0, 0, width, height);
    pictures.forEach((picture) => {
      c.globalAlpha = Number(getComputedStyle(picture).opacity); // One scene may be fading to the next.
      c.drawImage(picture, 0, 0, width, height);
    });
    c.globalAlpha = 1;
    c.globalCompositeOperation = 'destination-in';
    c.drawImage(mask.canvas, 0, 0, width, height);
    c.globalCompositeOperation = 'source-over';
    c.drawImage(bank.canvas, 0, 0, width, height);
    if (presence < 1) {
      c.globalCompositeOperation = 'destination-in';
      c.fillStyle = `rgba(0, 0, 0, ${presence})`;
      c.fillRect(0, 0, width, height);
      c.globalCompositeOperation = 'source-over';
    }
    c.save();
    paintOver(c, reach); // The birds, which no fog wipes away.
    c.restore();
  }

  /** Coming out or going back, the front of the fog drags the air with it and rolls up. */
  function rollFront(way) {
    for (let k = 0; k < 5; k++) {
      const turn = (Math.random() * Math.PI) / 2;
      const speed = way * (20 + Math.random() * 90);
      if (inColumn) {
        fluid.blow(Math.random() * size.width, (1 - reach) * size.height, 0, -speed);
        continue;
      }
      const [right, up] = [Math.cos(turn), Math.sin(turn)];
      const out = reach / Math.sqrt(Math.sqrt(right ** 4 + up ** 4));
      fluid.blow(right * out * size.width, (1 - up * out) * size.height, right * speed, -up * speed);
    }
  }

  /** Let the fog move on, then work out how it lies. */
  function flow(seconds, look, pointer, lamp) {
    billow ||= makeBillow();
    mist ||= makeMist();
    time += seconds;
    fluid.step(seconds);
    if (fluid.stirred()) worn.carry((from, to) => fluid.carry(from, to, MASK.width, MASK.height, seconds, HOLES_DRIFT), pointer, size);
    worn.gather(seconds);
    worn.loosen(seconds, size);
    if (out) worn.heal(seconds, pointer, size);
    else if (from) worn.release(from, leaving * LET_GO, seconds, size);
    shape(seconds, look, lamp);
  }

  const inside = ({ x, y }) => ({ x: x - size.left, y: y - size.top });

  return {
    reach: () => reach,
    startShare,
    /** Once out, how far to be out, from 0 to 1. */
    stopAt(share) {
      rest = share;
    },
    /** Appear there in place, instead of rolling out to it. */
    fadeInAt(share) {
      rest = share;
      reach = share;
      presence = 0;
    },
    /** Roll out over a `{ left, right, top, bottom }` box in the window, all of it unless told to stop. */
    rollOut(home, box) {
      const ratio = Math.min(2, window.devicePixelRatio || 1);
      canvas.width = Math.round((box.right - box.left) * ratio);
      canvas.height = Math.round((box.bottom - box.top) * ratio);
      canvas.style.width = `${box.right - box.left}px`;
      canvas.style.height = `${box.bottom - box.top}px`;
      size = { width: box.right - box.left, height: box.bottom - box.top };
      this.moveTo(box);
      homeShare = (home.right - home.left) / size.width;
      homeHeight = (home.bottom - home.top) / size.height;
      litFrom = {}; // The box may be another size.
      worn.clear();
      swell.fill(0);
      fluid.reset(size);
      owed = CALM_SECONDS;
      wiped = 0;
      out = true;
      rest = 1;
      presence = 1;
      if (!canvas.isConnected) container.append(canvas);
    },
    /** The same box is somewhere else in the window now. */
    moveTo({ left, top }) {
      canvas.style.left = `${left}px`;
      canvas.style.top = `${top}px`;
      size.left = left;
      size.top = top;
    },
    /** The pointer went from one `{ x, y }` in the window to another. */
    wipe(from, to) {
      worn.wipe(inside(from), inside(to), size);
      fluid.push(inside(from), inside(to));
    },
    wiped: () => wiped,
    /** How solid the scene is at a place in the window, from 0 where it is wiped away or has not come to 1. */
    solidAt(x, y) {
      const i = Math.floor(((x - size.left) / size.width) * MASK.width);
      const j = Math.floor(((y - size.top) / size.height) * MASK.height);
      return i < 0 || j < 0 || i >= MASK.width || j >= MASK.height ? 0 : maskData.data[(j * MASK.width + i) * 4 + 3] / 255;
    },
    /** Go back. Swept away by a pointer at `place`, what is left also goes outward from there. */
    recede(place) {
      from = place ? inside(place) : null;
      out = false;
      leaving = 0;
    },
    clear() {
      out = false;
      reach = 0;
      canvas.remove();
    },
    /**
     * Move the edge on and draw it, then whatever `paintOver(context, reach)` puts on top. Returns
     * false once it has all gone back. What was wiped closes, but not around `pointer`.
     * `lamp` is `{ x, y, beam }`: where in the box the light comes from, and the angles it goes out between.
     */
    step(seconds, pictures, look, paintOver, pointer, lamp) {
      if (out) presence = Math.min(1, presence + seconds / FADE_SECONDS);
      const to = out ? rest : 0;
      const by = Math.max(Math.abs(to - reach) * (out ? OUT_RATE : BACK_RATE), LEAST_SPEED) * seconds * (out ? 1 : smooth(-0.1, TURN_SECONDS, (leaving += seconds)));
      const rolling = Math.abs(to - reach) > 0.02;
      if (rolling) rollFront(Math.sign(to - reach));
      reach = Math.abs(to - reach) <= by ? to : reach + Math.sign(to - reach) * by;
      if (!out && lasting() === 0) {
        canvas.remove();
        return false;
      }
      owed += seconds;
      if (rolling || worn.any() || fluid.stirred() || owed >= CALM_SECONDS) {
        flow(owed, look, pointer && inside(pointer), lamp);
        owed = 0;
      }
      draw(pictures, paintOver);
      return true;
    },
  };
}
