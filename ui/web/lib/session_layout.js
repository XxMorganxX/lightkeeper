// Where each card of the map goes : projects side by side in rows, as large as the
// window allows. Plain functions; sizes are in the map's own units, which the view scales.

// `compact` holds two lines of title and the state at the largest sizes session_map.css gives them.
export const CARD = { w: 264, h: 164, compact: 118 };
const GAP = 20;
const LABEL = 46;
export const PLAN = { w: 300, h: 56 };
const UNDER_PLAN = 38;
const BETWEEN = 64;
const COLUMNS = [1, 2, 3, 4, 6, 8, 12];
// Below this scale the lines on a card cannot be read, so it goes without them.
export const READABLE = 0.55;

/** The cards by project, in an order that does not change as they come and go; plans before loose runs. */
export function grouped(cards) {
  const projects = new Map();
  for (const card of cards) {
    if (!projects.has(card.project)) projects.set(card.project, new Map());
    const clusters = projects.get(card.project);
    if (!clusters.has(card.planId)) clusters.set(card.planId, { plan: card.planId ? { id: card.planId, title: card.planTitle || 'Plan' } : null, cards: [] });
    clusters.get(card.planId).cards.push(card);
  }
  const text = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
  return [...projects].sort(([a], [b]) => (a === null) - (b === null) || text(a, b)).map(([project, clusters]) => ({
    project,
    clusters: [...clusters.values()].sort((a, b) => !a.plan - !b.plan || text(a.plan?.id, b.plan?.id))
      .map((c) => ({ ...c, cards: c.cards.sort((a, b) => a.block - b.block || a.since - b.since || text(a.id, b.id)) })),
  }));
}

function clusterBox(cluster, columns, cardHeight) {
  const count = cluster.cards.length;
  const across = Math.min(columns, count);
  const cardsWidth = across * CARD.w + (across - 1) * GAP;
  const width = Math.max(cardsWidth, cluster.plan ? PLAN.w : 0);
  const top = cluster.plan ? PLAN.h + UNDER_PLAN : 0;
  const cards = cluster.cards.map((card, i) => {
    const row = Math.floor(i / across);
    const inRow = Math.min(across, count - row * across);
    return { id: card.id, x: (width - (inRow * CARD.w + (inRow - 1) * GAP)) / 2 + (i % across) * (CARD.w + GAP), y: top + row * (cardHeight + (cluster.plan ? UNDER_PLAN : GAP)) };
  });
  return { width, height: cards.at(-1).y + cardHeight, cards, plan: cluster.plan && { ...cluster.plan, x: (width - PLAN.w) / 2, y: 0 } };
}

function groupBox(group, columns, cardHeight) {
  let x = 0;
  const clusters = group.clusters.map((cluster) => {
    const box = { ...clusterBox(cluster, columns, cardHeight), x };
    x += box.width + GAP * 2;
    return box;
  });
  return { width: x - GAP * 2, height: LABEL + Math.max(...clusters.map((c) => c.height)), clusters };
}

// Projects one after another, a new row when the next would go past `limit`.
function inRows(boxes, limit) {
  const rows = [];
  for (const box of boxes) {
    const row = rows.at(-1);
    if (row && row.width + BETWEEN + box.width <= limit) { row.boxes.push(box); row.width += BETWEEN + box.width; row.height = Math.max(row.height, box.height); }
    else rows.push({ boxes: [box], width: box.width, height: box.height });
  }
  return { rows, width: Math.max(...rows.map((r) => r.width)), height: rows.reduce((sum, r) => sum + r.height, 0) + GAP * 2 * (rows.length - 1) };
}

function best(groups, width, height, cardHeight) {
  let found = null;
  for (const columns of COLUMNS) {
    const boxes = groups.map((group) => groupBox(group, columns, cardHeight));
    const widest = Math.max(...boxes.map((b) => b.width));
    const total = boxes.reduce((sum, b) => sum + b.width + BETWEEN, 0);
    // From a column of projects to a single row, a few widths in between.
    for (let step = 0; step <= 12; step += 1) {
      const plan = inRows(boxes, widest + (total - widest) * (step / 12));
      const scale = Math.min(width / plan.width, height / plan.height);
      if (!found || scale > found.scale + 1e-6) found = { ...plan, scale };
    }
  }
  return found;
}

/** @returns {{width, height, scale, compact, cardHeight, cards: Map, labels: object[], plans: object[]}} */
export function layOut(groups, width, height) {
  if (!groups.length) return { width: 0, height: 0, scale: 1, compact: false, cardHeight: CARD.h, cards: new Map(), labels: [], plans: [] };
  let cardHeight = CARD.h;
  let chosen = best(groups, width, height, cardHeight);
  const compact = chosen.scale < READABLE;
  if (compact) {
    cardHeight = CARD.compact;
    chosen = best(groups, width, height, cardHeight);
  }
  const map = { width: chosen.width, height: chosen.height, scale: chosen.scale, compact, cardHeight, cards: new Map(), labels: [], plans: [] };
  let y = 0;
  let index = 0;
  for (const row of chosen.rows) {
    let x = (chosen.width - row.width) / 2;
    for (const box of row.boxes) {
      map.labels.push({ project: groups[index].project, x, y, width: box.width });
      index += 1;
      for (const cluster of box.clusters) {
        const left = x + cluster.x;
        const top = y + LABEL;
        for (const card of cluster.cards) map.cards.set(card.id, { x: left + card.x, y: top + card.y });
        if (cluster.plan) map.plans.push({ id: cluster.plan.id, title: cluster.plan.title, x: left + cluster.plan.x, y: top, cards: cluster.cards.map((c) => c.id) });
      }
      x += box.width + BETWEEN;
    }
    y += row.height + GAP * 2;
  }
  return map;
}
