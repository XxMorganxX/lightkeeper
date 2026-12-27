// Groups of tasks, made in code. Pure: no network, no clock, no randomness, so the
// page and the proposer get the same groups from the same tasks, in any order.
//
// What the tasks point at decides who belongs together, and a model may only judge the result.
// Two tasks are tied by what both point at: a note, a linked ticket, a blocker, and (weakly) the
// folder their notes sit in. Each tie is damped by how many tasks share it, so a note every task cites ties
// none of them. Words tie nothing by themselves: they only add to a pair that already shares
// something. A project is a boundary, never a tie.
//
// Groups come from average-link merging: the two groups whose tasks are most tied on average
// are joined, down to `threshold`, never past `max_size`. Average-link, not single-link, so a
// chain of pairwise ties does not become one group.

export const GROUPING_DEFAULTS = Object.freeze({
  weights: Object.freeze({ note: 1, ticket: 1, blocker: 1, folder: 0.3, words: 0.5 }),
  words_floor: 0.08,
  threshold: 0.25,
  max_size: 8,
});

const KIND_ORDER = ['blocker', 'ticket', 'note', 'folder'];
const STOP_WORDS = new Set(('the and for with that this from into are was were will has have had not but its can per via when then than them they their '
  + 'you your our out all any each one two new use used using add adds make made task tasks done does').split(' '));

// ITEM-9 before ITEM-10.
function byRef(a, b) {
  return String(a).localeCompare(String(b), 'en', { numeric: true });
}

const round = (value) => Math.round(value * 1000) / 1000;
const pairKey = (a, b) => (byRef(a, b) <= 0 ? `${a}|${b}` : `${b}|${a}`);

function settingsOf(options) {
  return { ...GROUPING_DEFAULTS, ...options, weights: { ...GROUPING_DEFAULTS.weights, ...(options.weights || {}) } };
}

/** The boundary a task groups inside: its project, else its repo, else none. */
export function boundaryOf(task) {
  return task.project || task.repo || null;
}

function folderOf(path) {
  const parts = String(path || '').split('/').filter(Boolean);
  return parts.length > 1 ? parts.slice(0, -1).join('/') : null;
}

/** What one task points at, as `kind:id` anchors. */
function anchorsOf(task) {
  const anchors = new Set();
  for (const id of task.note_ids || []) anchors.add(`note:${id}`);
  for (const id of task.links || []) anchors.add(`ticket:${id}`);
  for (const entry of task.reading || []) {
    const folder = folderOf(entry && entry.path);
    if (folder) anchors.add(`folder:${folder}`);
  }
  return anchors;
}

function wordsOf(task) {
  const text = [task.title, task.outcome, ...(task.done_when || [])].join(' ').toLowerCase();
  return (text.match(/[a-z0-9]{3,}/g) || []).filter((word) => !STOP_WORDS.has(word));
}

/** Cosine of two tasks' words, each word weighted by how rare it is among `count` tasks. */
function wordTies(tasks) {
  const counts = tasks.map((task) => {
    const seen = new Map();
    for (const word of wordsOf(task)) seen.set(word, (seen.get(word) || 0) + 1);
    return seen;
  });
  const spread = new Map();
  for (const seen of counts) for (const word of seen.keys()) spread.set(word, (spread.get(word) || 0) + 1);
  const vectors = counts.map((seen) => {
    const vector = new Map();
    let square = 0;
    for (const [word, times] of seen) {
      const value = times * Math.log(1 + tasks.length / spread.get(word));
      vector.set(word, value);
      square += value * value;
    }
    return { vector, length: Math.sqrt(square) };
  });
  return (i, j) => {
    const a = vectors[i];
    const b = vectors[j];
    if (!a.length || !b.length) return 0;
    let dot = 0;
    for (const [word, value] of a.vector) dot += value * (b.vector.get(word) || 0);
    return dot / (a.length * b.length);
  };
}

/** The ties between the tasks of one boundary: `{weights: Map(pair -> weight), shared}`. */
function tiesOf(tasks, settings) {
  const holders = new Map();
  tasks.forEach((task) => {
    for (const anchor of anchorsOf(task)) holders.set(anchor, [...(holders.get(anchor) || []), task.ref]);
  });
  const weights = new Map();
  const add = (a, b, weight) => weights.set(pairKey(a, b), (weights.get(pairKey(a, b)) || 0) + weight);
  const shared = [];
  for (const anchor of [...holders.keys()].sort()) {
    const refs = holders.get(anchor);
    if (refs.length < 2) continue;
    const kind = anchor.slice(0, anchor.indexOf(':'));
    const weight = (settings.weights[kind] || 0) / Math.log2(1 + refs.length);
    shared.push({ kind, id: anchor.slice(kind.length + 1), refs });
    for (let i = 0; i < refs.length; i += 1) for (let j = i + 1; j < refs.length; j += 1) add(refs[i], refs[j], weight);
  }
  const here = new Set(tasks.map((task) => task.ref));
  for (const task of tasks) {
    for (const blocker of task.blocked_by || []) {
      if (!here.has(blocker) || blocker === task.ref) continue;
      add(task.ref, blocker, settings.weights.blocker);
      shared.push({ kind: 'blocker', id: blocker, refs: [blocker, task.ref].sort(byRef) });
    }
  }
  // Words add to a tie; they never make one.
  const cosine = wordTies(tasks);
  const index = new Map(tasks.map((task, position) => [task.ref, position]));
  for (const key of [...weights.keys()]) {
    const [a, b] = key.split('|');
    const alike = cosine(index.get(a), index.get(b));
    if (alike >= settings.words_floor) weights.set(key, weights.get(key) + settings.weights.words * alike);
  }
  return { weights, shared };
}

function averageLink(refs, weights, settings) {
  let clusters = refs.map((ref) => [ref]);
  const between = (a, b) => {
    let sum = 0;
    for (const x of a) for (const y of b) sum += weights.get(pairKey(x, y)) || 0;
    return sum / (a.length * b.length);
  };
  for (;;) {
    let best = null;
    for (let i = 0; i < clusters.length; i += 1) {
      for (let j = i + 1; j < clusters.length; j += 1) {
        if (clusters[i].length + clusters[j].length > settings.max_size) continue;
        const tie = between(clusters[i], clusters[j]);
        // Clusters stay sorted by their first ref, so the first strongest pair is the same in any input order.
        if (tie >= settings.threshold && (!best || tie > best.tie + 1e-12)) best = { i, j, tie };
      }
    }
    if (!best) return clusters;
    const joined = [...clusters[best.i], ...clusters[best.j]].sort(byRef);
    clusters = clusters.filter((_, position) => position !== best.i && position !== best.j);
    clusters.push(joined);
    clusters.sort((a, b) => byRef(a[0], b[0]));
  }
}

/**
 * @param {object[]} tasks Tasks as a source gives them (SPEC, Sources and connectors). Closed tasks and
 * repeated refs are left out.
 * @param {object} [options] Overrides of GROUPING_DEFAULTS (`ui/research/config.json` `grouping`).
 * @returns {{groups: {id: string, project: string|null, refs: string[], cohesion: number,
 *   binds: {kind: string, id: string, refs: string[]}[], members: {ref: string, score: number}[]}[], singles: string[]}}
 *   `cohesion` is the share of the group's ties that stay inside it; a member's `score` is the
 *   share of its own ties that do. `binds` is what two or more members point at.
 */
export function groupTasks(tasks, options = {}) {
  const settings = settingsOf(options);
  const open = new Map();
  for (const task of tasks || []) if (task && typeof task.ref === 'string' && !task.closed && !open.has(task.ref)) open.set(task.ref, task);
  const boundaries = new Map();
  for (const task of open.values()) {
    const key = boundaryOf(task) || '';
    boundaries.set(key, [...(boundaries.get(key) || []), task]);
  }
  const groups = [];
  const singles = [];
  for (const key of [...boundaries.keys()].sort()) {
    const members = boundaries.get(key).sort((a, b) => byRef(a.ref, b.ref));
    const { weights, shared } = tiesOf(members, settings);
    const total = new Map();
    for (const [pair, weight] of weights) for (const ref of pair.split('|')) total.set(ref, (total.get(ref) || 0) + weight);
    for (const cluster of averageLink(members.map((task) => task.ref), weights, settings)) {
      if (cluster.length < 2) {
        singles.push(cluster[0]);
        continue;
      }
      const inside = new Set(cluster);
      const within = new Map(cluster.map((ref) => [ref, 0]));
      let internal = 0;
      for (const [pair, weight] of weights) {
        const [a, b] = pair.split('|');
        if (!inside.has(a) || !inside.has(b)) continue;
        internal += weight;
        within.set(a, within.get(a) + weight);
        within.set(b, within.get(b) + weight);
      }
      const touching = cluster.reduce((sum, ref) => sum + (total.get(ref) || 0), 0) - internal;
      groups.push({
        id: cluster.join('+'),
        project: key || null,
        refs: cluster,
        cohesion: touching > 0 ? round(internal / touching) : 1,
        binds: shared
          .map((bind) => ({ kind: bind.kind, id: bind.id, refs: bind.refs.filter((ref) => inside.has(ref)).sort(byRef) }))
          .filter((bind) => bind.refs.length > 1)
          .sort((a, b) => b.refs.length - a.refs.length || KIND_ORDER.indexOf(a.kind) - KIND_ORDER.indexOf(b.kind) || a.id.localeCompare(b.id)),
        members: cluster.map((ref) => ({ ref, score: total.get(ref) ? round(within.get(ref) / total.get(ref)) : 1 })),
      });
    }
  }
  groups.sort((a, b) => byRef(a.refs[0], b.refs[0]));
  return { groups, singles: singles.sort(byRef) };
}
