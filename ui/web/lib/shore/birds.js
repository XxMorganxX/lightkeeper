// The birds, drawn to be looked at on their own and still read at ten pixels wide.
// The same species data dresses two rigs: the resting bird here, and the flying one in flight.js.
// Each is drawn in one of several hands (`style`): feathers by default, or paper, wash, fluff or
// facet. Units: about 100 to a bird. Flying birds are centred on the origin; resting ones stand
// on it.

import { TAU, alpha, around, contour, dipped, down, feather, finish, hex, lerp, lifted, rim, ring } from './pen.js';
import { drawFlight } from './flight.js';

/** `beat` is wingbeats a second; the rest is shape and colour, in the terms the two rigs draw by. */
export const SPECIES = {
  tufted: {
    body: '#39405A',
    shade: '#23283C',
    wing: '#2A3048',
    covert: '#434B68',
    far: '#1F2740',
    tip: '#151B2D',
    bill: '#F0602B',
    billTip: '#F26A35',
    legs: '#F0602B',
    line: '#28324A',
    blush: '#F6A98F',
    mantle: '#2B3550',
    puffin: true,
    span: 0.72,
    chord: 0.86,
    tail: 14,
    head: 17,
    plump: 1.1,
    lean: -0.24,
    plume: '#F8D272',
    beat: 4.6,
  },
  moonplume: {
    body: '#6C6F9A',
    shade: '#464A74',
    wing: '#4A4E7C',
    covert: '#666B9B',
    far: '#393D66',
    tip: '#2B2E52',
    bill: '#F2A93B',
    billTip: '#F26A35',
    legs: '#F2A93B',
    line: '#2D3054',
    blush: '#F6A98F',
    mantle: '#4A4E7C',
    puffin: true,
    span: 0.72,
    chord: 0.86,
    tail: 14,
    head: 18,
    plump: 1.1,
    lean: -0.24,
    plume: '#F1F4FF',
    plumeTip: '#C9D3FF',
    plumeLine: '#7C84B8',
    plumes: 6,
    dark: false,
    beat: 4.6,
  },
  puffling: {
    body: '#F4F5F8',
    shade: '#C6CCDA',
    wing: '#7E88A3',
    covert: '#98A2BB',
    far: '#69728D',
    tip: '#525B75',
    bill: '#666D82',
    billTip: '#454B5E',
    legs: '#8F8996',
    line: '#646D88',
    blush: '#F6A98F',
    mantle: '#7A849F',
    puffin: true,
    span: 0.55,
    chord: 0.86,
    tail: 8,
    head: 21,
    plump: 1.1,
    lean: -0.1,
    style: 'fluff',
    face: '#DCE1EA',
    plainBill: true,
    dark: false,
    wide: 1.04,
    tall: 0.82,
    billSize: 0.72,
    eye: 1.2,
    beat: 5,
  },
  crystal: {
    body: '#FFFFFF',
    shade: '#BFD3EA',
    wing: '#2C3A5E',
    covert: '#4A6090',
    far: '#1E2947',
    tip: '#141B30',
    bill: '#F26A35',
    billTip: '#F26A35',
    legs: '#F58133',
    line: '#28324A',
    blush: '#F6A98F',
    mantle: '#2C3A5E',
    puffin: true,
    span: 0.8,
    chord: 0.95,
    tail: 14,
    head: 17.5,
    plump: 1.1,
    lean: -0.24,
    style: 'facet',
    beat: 4.6,
  },
  snowball: {
    body: '#FFFFFF',
    shade: '#D3DFEC',
    wing: '#8CA8C9',
    covert: '#ABC1DA',
    far: '#6E89AD',
    tip: '#2F3F5A',
    bill: '#FFB22E',
    billTip: '#FFB22E',
    legs: '#FFB22E',
    line: '#6E86A6',
    blush: '#F7A79B',
    span: 0.8,
    chord: 1.05,
    tail: 15,
    head: 20,
    plump: 1,
    lean: 0,
    style: 'paper',
    wide: 1.06,
    tall: 0.88,
    billSize: 0.72,
    eye: 1.05,
    beat: 3,
  },
  fledgling: {
    body: '#F6ECDF',
    shade: '#D2BC9F',
    wing: '#B99F81',
    covert: '#D8C4A8',
    far: '#9D8466',
    tip: '#5C4737',
    bill: '#5A4B46',
    billTip: '#2F2727',
    legs: '#DDA58F',
    line: '#8A6F55',
    blush: '#F7A79B',
    span: 0.86,
    chord: 1,
    tail: 18,
    head: 18.5,
    plump: 1,
    lean: 0,
    style: 'fluff',
    speck: '#8C7054',
    wide: 1.02,
    tall: 0.9,
    billSize: 0.8,
    eye: 1.18,
    beat: 3,
  },
  snowdown: {
    body: '#FFFFFF',
    shade: '#CBD6E6',
    wing: '#E4EAF3',
    covert: '#F6F8FC',
    far: '#BFCADB',
    tip: '#98A6BE',
    bill: '#8C9BB4',
    billTip: '#5E6B86',
    legs: '#6A7690',
    line: '#8496B2',
    blush: '#F2A47C',
    span: 0.72,
    chord: 1.05,
    tail: 10,
    head: 20,
    plump: 0.92,
    lean: -0.1,
    style: 'fluff',
    mask: '#56607A',
    maskSize: 0.82,
    wide: 1.1,
    tall: 0.88,
    billSize: 0.95,
    eye: 1.2,
    beat: 3.4,
  },
  rosy: {
    body: '#FFF6F4',
    shade: '#F3C3C6',
    wing: '#B4C0DC',
    covert: '#D3DAEC',
    far: '#A3AFCF',
    tip: '#8390B8',
    bill: '#40364A',
    billTip: '#40364A',
    legs: '#E2604F',
    line: '#A58CA6',
    blush: '#F28C8F',
    span: 1.08,
    chord: 0.86,
    tail: 28,
    head: 15,
    plump: 0.96,
    lean: 0,
    style: 'wash',
    rose: '#F59AA4',
    collar: '#40364A',
    billSize: 0.72,
    beat: 2.5,
  },
};

const dressed = new Map();
/** A species' colours by day or under a night sky. */
function dress(species, night) {
  const key = species + night;
  if (!dressed.has(key)) {
    const sp = { ...SPECIES[species] };
    if (night)
      Object.keys(sp).forEach((k) => {
        if (typeof sp[k] === 'string' && sp[k][0] === '#') sp[k] = hex(sp[k], '#2B4A7C', k === 'shade' || k === 'far' ? 0.36 : 0.13);
      });
    if (night && sp.puffin && sp.dark !== false)
      Object.assign(sp, sp.plume ? { body: '#4C5678', shade: '#333C5A' } : {}, {
        line: '#8CA3CC',
        wing: '#3E4D72',
        covert: '#55668E',
        far: '#33415F',
        mantle: '#3A4869',
        tip: '#222C46',
      }); // Moonlit, or the dark sky swallows it.
    dressed.set(key, sp);
  }
  return dressed.get(key);
}

function collar(c, sp, x, y, r) {
  if (!sp.collar) return;
  c.strokeStyle = sp.collar;
  c.lineWidth = 2;
  c.beginPath();
  c.arc(x, y, r * 1.02, 0.28, 2.75);
  c.stroke();
}

function bill(c, sp, r, open) {
  const x = r * 0.8;
  if (sp.billSize) {
    c.save();
    c.translate(x, 1.5);
    c.scale(sp.billSize, sp.billSize);
    c.translate(-x, -1.5);
  }
  billShape(c, sp, r, open, x);
  if (sp.billSize) c.restore();
}
function billShape(c, sp, r, open, x) {
  if (sp.puffin && !sp.plainBill) {
    c.save();
    c.translate(x - 1, 1.5);
    c.rotate(-open * 0.12);
    const beak = new Path2D('M0,-9.5 C8,-11 17,-5 18.5,2.5 C15,5.5 7,8.6 0,8 Z');
    c.fillStyle = sp.bill;
    c.fill(beak);
    c.save();
    c.clip(beak);
    c.fillStyle = hex(sp.wing, '#7E93B8', 0.55);
    c.fillRect(-1, -13, 6, 26);
    c.strokeStyle = '#FFD98A';
    c.lineWidth = 2;
    c.beginPath();
    c.moveTo(6, -13);
    c.quadraticCurveTo(8.4, 0, 6, 12);
    c.stroke();
    c.strokeStyle = alpha('#FFFFFF', 0.45);
    c.lineWidth = 1.2;
    c.beginPath();
    c.moveTo(11.5, -11);
    c.quadraticCurveTo(13.6, 0, 11, 10);
    c.stroke();
    c.restore();
    c.strokeStyle = alpha('#7A2A1E', 0.65);
    c.lineWidth = 1;
    c.beginPath();
    c.moveTo(1, 1.6);
    c.quadraticCurveTo(9, 0.8, 18, 2.6);
    c.stroke();
    c.fillStyle = '#FFC23D';
    c.beginPath();
    c.ellipse(0.5, 2.4, 1.9, 2.7, 0, 0, TAU);
    c.fill();
    c.restore();
    return;
  }
  const long = 13.5;
  const deep = 4;
  const half = (up, turn) => {
    c.save();
    c.translate(x, 1.5);
    c.rotate(turn);
    c.beginPath();
    c.moveTo(-1, up * -deep);
    if (up > 0) {
      c.bezierCurveTo(long * 0.5, -deep, long * 0.92, -deep * 0.5, long, 2);
      c.lineTo(-1, 0.8);
    } else {
      c.bezierCurveTo(long * 0.4, deep * 0.95, long * 0.7, deep * 0.6, long * 0.93, 0.8);
      c.lineTo(-1, 0.4);
    }
    c.closePath();
    c.fillStyle = dipped(c, 0, 0, 0, long, up > 0 ? sp.bill : hex(sp.bill, '#7A4A2A', 0.16), sp.billTip, 0.62);
    c.fill();
    c.restore();
  };
  half(-1, open * 0.34);
  half(1, -open * 0.14);
}

/** The head: large, round and low-eyed, which is most of what makes them sweet. */
function head(c, sp, x, y, { tilt = 0, blink = 0, open = 0, fill }) {
  const r = sp.head;
  c.save();
  c.translate(x, y);
  c.rotate(tilt);
  bill(c, sp, r, open);
  const skull = new Path2D();
  skull.ellipse(0, 0, r * 1.03, r, 0, 0, TAU);
  c.fillStyle = fill;
  if (sp.style === 'paper') lifted(c, 3, () => c.fill(skull));
  else c.fill(skull);
  c.save();
  c.clip(skull);
  if (sp.puffin) {
    c.fillStyle = sp.mantle;
    c.fillRect(-r * 1.2, -r * 1.2, r * 2.4, r * 2.4);
    const g = c.createRadialGradient(r * 0.4, -r * 0.1, 0, r * 0.3, 0, r);
    g.addColorStop(0, sp.face || '#F6F8FB');
    g.addColorStop(1, sp.face ? sp.face : sp.plume ? '#C9D3E4' : sp.shade);
    c.fillStyle = g;
    c.beginPath();
    c.ellipse(r * 0.42, r * 0.08, r * 0.78, r * 0.72, -0.1, 0, TAU);
    c.fill();
  }
  if (sp.mask) {
    c.fillStyle = sp.mask;
    c.beginPath();
    c.ellipse(r * 0.62, r * 0.05, r * 0.78 * sp.maskSize, r * 0.72 * sp.maskSize, 0, 0, TAU);
    c.fill();
  }
  if (sp.speck) {
    c.fillStyle = alpha(sp.speck, 0.5);
    [
      [-0.5, -0.5],
      [-0.1, -0.72],
      [0.3, -0.66],
      [-0.7, 0],
      [-0.35, -0.15],
      [-0.5, 0.45],
      [0, -0.38],
    ].forEach(([u, v]) => {
      c.beginPath();
      c.ellipse(u * r, v * r, 1.7, 1, 0.6, 0, TAU);
      c.fill();
    });
  }
  if (sp.style === 'facet') {
    c.restore();
    finish(c, sp, skull, [-r, -r, r, r]);
    c.save();
    c.clip(skull);
  }
  c.fillStyle = alpha(sp.blush, 0.55);
  c.beginPath();
  c.ellipse(r * 0.18, r * 0.46, r * 0.24, r * 0.15, 0, 0, TAU);
  c.fill();
  c.restore();
  const ex = r * 0.42;
  const ey = r * -0.04;
  const er = r * 0.215 * (sp.eye || 1);
  if (sp.plume) {
    const many = sp.plumes || 4;
    for (let i = 0; i < many; i++)
      feather(
        c,
        r * 0.2,
        -r * 0.42 + i * 1.3,
        Math.PI - 0.18 - i * 0.2 + tilt * 0.6,
        r * (1.5 - i * 0.1),
        2.3,
        i % 2 ? sp.plumeTip || '#FFE7A8' : sp.plume,
        alpha(sp.plumeLine || '#A8752A', 0.45),
      );
  }
  if (sp.puffin && !sp.plainBill) {
    c.fillStyle = '#E0573A';
    c.beginPath();
    c.arc(ex, ey, er * 1.3, 0, TAU);
    c.fill();
  }
  if (blink > 0.5) {
    c.fillStyle = sp.puffin ? '#EDF1F7' : '#FFFFFF';
    c.beginPath();
    c.arc(ex, ey, er * 1.3, 0, TAU);
    c.fill();
    c.strokeStyle = '#1B2233';
    c.lineWidth = 1.3;
    c.lineCap = 'round';
    c.beginPath();
    c.arc(ex, ey - er * 0.5, er, 0.35, Math.PI - 0.35);
    c.stroke();
  } else {
    c.fillStyle = '#141A29';
    c.beginPath();
    c.arc(ex, ey, er, 0, TAU);
    c.fill();
    c.fillStyle = '#FFFFFF';
    c.beginPath();
    c.arc(ex + er * 0.3, ey - er * 0.36, er * 0.38, 0, TAU);
    c.fill();
    c.fillStyle = alpha('#9FC4F2', 0.8);
    c.beginPath();
    c.arc(ex - er * 0.3, ey + er * 0.42, er * 0.2, 0, TAU);
    c.fill();
  }
  c.restore();
}

/**
 * Draw one bird at the origin. A resting bird faces right; a flying one takes its heading from
 * `flight` (see flight.js): yaw, pitch, roll, phase, effort, fold and spread.
 */
export function drawBird(c, species, { pose = 'fly', time = 0, seed = 0, light = null, night = false, ...flight }) {
  const sp = dress(species, night);
  const edge = alpha(sp.line, 0.75);
  const edgeWidth = 2.6;
  const blink = (time * 0.31 + seed) % 1 > 0.965 ? 1 : 0;
  c.save();
  c.lineJoin = 'round';
  c.lineCap = 'round';

  if (pose === 'fly') {
    drawFlight(c, sp, { ...flight, edge, edgeWidth, blink, light });
    c.restore();
    return;
  }

  // Resting: standing on the origin, or sitting in water that hides the feet and belly.
  const afloat = pose === 'float';
  const cycle = (time * 0.17 + seed * 0.37) % 1;
  const w = sp.plump;
  const breathe = 1 + Math.sin(time * 2.1 + seed) * 0.012;
  const look = Math.sin(time * 0.6 + seed * 3) > 0.35 ? 1 : 0;
  const ease = (from, to) => {
    const t = (cycle - from) / (to - from);
    return t > 0 && t < 1 ? Math.sin(t * Math.PI) : 0;
  };
  const call = ease(0.42, 0.5);
  const nod = ease(0.7, 0.78);
  const ruffle = ease(0.9, 0.97) * Math.sin(time * 34);
  if (afloat) {
    c.rotate(Math.sin(time * 1.5 + seed) * 0.05);
    c.beginPath();
    c.rect(-90, -120, 180, 120);
    c.clip();
    c.translate(0, 17);
  } else {
    c.strokeStyle = sp.legs;
    c.lineWidth = 3;
    c.fillStyle = sp.legs;
    [
      [-5, -5],
      [7, 7],
    ].forEach(([top, x]) => {
      c.beginPath();
      c.moveTo(top, -16);
      c.lineTo(x, -2);
      c.stroke();
      c.beginPath();
      c.moveTo(x - 2.5, -2.6);
      c.quadraticCurveTo(x + 5, -3, x + 10, -0.3);
      c.quadraticCurveTo(x + 3, 1, x - 3.5, 0);
      c.closePath();
      c.fill();
    });
  }
  c.save();
  c.translate(0, -12);
  c.rotate(sp.lean + ruffle * 0.03);
  c.scale(1 / breathe, breathe);
  c.translate(0, 12);
  const wide = sp.wide || 1;
  const tall = sp.tall || 1;
  const outline = `M-36,-17 C-36,${-34 * w - 3} -14,-55 8,-55 C${27 * w},-52 ${31 * w},-26 ${17 * w},-15 C4,-7 -24,-8 -36,-17 Z`;
  const shape = new Path2D(outline);
  const body = new Path2D();
  body.addPath(shape, new DOMMatrix([wide, 0, 0, tall, 0, 0]));
  const hx = 11 + look * 1.5;
  const hy = (-58 + (sp.puffin ? -2 : 0)) * tall + nod * 6;
  const all = new Path2D();
  all.addPath(body);
  all.ellipse(hx, hy, sp.head * 1.03, sp.head, 0, 0, TAU);
  const tailFill = sp.mantle || hex(sp.body, sp.shade, 0.3);
  [-0.12, 0.06].forEach((d) => feather(c, -25, -18, Math.PI - 0.12 + d, sp.tail * 0.95, 5, tailFill, edge));
  contour(
    c,
    sp,
    all,
    edge,
    edgeWidth,
    () => [...around(outline, wide, tall), ...ring(hx, hy, sp.head)],
    (x, y) => x > -8 && y > -36 * tall,
  );
  const g = c.createRadialGradient(10, -40, 4, 0, -32, 46);
  g.addColorStop(0, sp.body);
  g.addColorStop(0.55, sp.body);
  g.addColorStop(1, sp.shade);
  c.fillStyle = g;
  c.fill(body);
  if (sp.mantle) {
    c.save();
    c.clip(body);
    c.fillStyle = sp.mantle;
    c.beginPath();
    c.moveTo(-50, -10);
    c.quadraticCurveTo(-6, -14, 4, -44);
    c.quadraticCurveTo(16, -36, 32, -42);
    c.lineTo(32, -80);
    c.lineTo(-50, -80);
    c.fill();
    c.restore();
  }
  finish(c, sp, body, [-38 * wide, -56 * tall, 32 * wide, -8 * tall]);
  collar(c, sp, hx - 1, hy, sp.head);
  if (!sp.style || sp.style === 'fluff')
    [
      [12, -32],
      [17, -27],
      [10, -23],
    ].forEach(([x, y]) => {
      c.strokeStyle = alpha(sp.line, 0.2);
      c.lineWidth = 1.1;
      c.beginPath();
      c.arc(x, y * tall, 2.6, 0.5, 2.5);
      c.stroke();
    });
  // The folded wing: long quills crossed over the tail, then two rows of smaller feathers.
  c.save();
  c.translate(-4 * wide, -40 * tall);
  c.scale(wide, tall);
  c.rotate(ruffle * 0.05);
  [
    [-8, 14, 40],
    [-7, 11.5, 40],
    [-6, 9, 37],
  ].forEach(([x, y, l]) => feather(c, x, y, Math.PI - 0.3, l * lerp(0.75, 1, sp.span - 0.2), 4.6, sp.tip, alpha(sp.line, 0.4)));
  const lid = new Path2D('M9,-3 C7,-13 -13,-11 -24,2 C-31,10 -36,17 -38,21 C-24,23 -4,20 4,11 C8,6 10,2 9,-3 Z');
  const shine = c.createLinearGradient(-4, -12, -14, 22);
  shine.addColorStop(0, sp.covert);
  shine.addColorStop(1, sp.wing);
  c.fillStyle = shine;
  if (sp.style === 'paper')
    lifted(c, 4, () => {
      c.fillStyle = sp.wing;
      c.fill(lid);
    });
  else c.fill(lid);
  if (sp.style === 'fluff')
    down(
      c,
      [
        [-20, 1, 3.6],
        [-28, 9, 3.3],
        [-34, 16, 3],
        [-26, 20, 2.2],
        [-16, 19, 1.9],
        [-6, 17, 1.7],
        [2, 12, 1.2],
      ],
      () => sp.wing,
      () => hex(sp.wing, sp.line, 0.25),
      4.2,
    );
  else if (sp.style !== 'paper' && sp.style !== 'wash') {
    c.strokeStyle = alpha(sp.line, 0.4);
    c.lineWidth = 1;
    c.stroke(lid);
  }
  if (sp.style === 'facet') finish(c, sp, lid, [-38, -12, 10, 22]);
  if (sp.style === 'paper') {
    c.save();
    c.clip(lid);
    lifted(c, 2.4, () => {
      c.fillStyle = sp.covert;
      c.beginPath();
      c.ellipse(-3, -4, 17, 10, -0.7, 0, TAU);
      c.fill();
    });
    c.restore();
  }
  if (sp.style !== 'paper' && sp.style !== 'facet') {
    c.save();
    c.clip(lid);
    c.strokeStyle = sp.style === 'wash' ? alpha('#FFFFFF', 0.75) : alpha(sp.puffin ? '#8FA0C6' : sp.line, 0.32);
    c.lineWidth = 1;
    [
      [-6, 0, 4],
      [-15, 5, 4],
      [-23, 11, 3],
    ].forEach(([x, y, n]) => {
      for (let i = 0; i < n; i++) {
        c.beginPath();
        c.arc(x + i * 5.6, y + i * 1.6, 4, 0.7, 2.9);
        c.stroke();
      }
    });
    c.restore();
  }
  c.restore();
  head(c, sp, hx, hy, { fill: sp.body, blink, open: call, tilt: -sp.lean + (look ? 0.05 : -0.09) + nod * 0.3 - call * 0.16 });
  rim(c, all, light, 0, -36);
  c.restore();
  c.restore();
}
