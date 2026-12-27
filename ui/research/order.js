// The research order (SPEC, Research, plans and checks): the job a research run is given, built from
// the tasks that every source holds for one repo.
//
// Which tasks a plan may cite is not decided here. The service says it of each task, as it does for the
// press that approves one (`can_start`), so a plan can never start work that press could not. Every other
// open task for the repo is context, with the service's reason why it cannot start.
//
// The order is cut to the service's limits here, deterministically, so the same tasks always
// give the same job. Plannable tasks are never dropped silently: past the cap they are given as
// context and named in `over_limit`.
//
// Words, limits and the prompt's framing live in research/config.json.
import { givenEvidence } from '../../lightkeeper/common/task_digest.js';
import { byRef } from '../server/source_tasks.js';
import { candidateKey, sha256Hex } from './key.js';
import { canStart, jobHolding } from '../web/lib/task_links.js';

const REPO = /^[A-Za-z0-9_.-]{1,100}\/[A-Za-z0-9_.-]{1,100}$/;
const CONTROL = /[\u0000-\u001f\u007f]/;
// The plannable tasks get at most this share of the room left after the framing; context and
// notes fill what they leave.
const PLANNABLE_SHARE = 0.7;

function fill(template, values) {
  return String(template).replace(/\{([a-z_]+)\}/g, (_, name) => (values[name] == null ? '' : String(values[name])));
}

function oneLine(text) {
  return String(text == null ? '' : text).replace(/\s+/g, ' ').trim();
}

function clip(text, max, marker) {
  if (text.length <= max) return text;
  const room = Math.max(0, max - marker.length - 1);
  return `${text.slice(0, room)} ${marker}`.slice(0, max);
}

function sameRepo(a, b) {
  return typeof a === 'string' && typeof b === 'string' && a.toLowerCase() === b.toLowerCase();
}

/** A repo slug the service would take. */
export function isRepoSlug(repo) {
  return typeof repo === 'string' && REPO.test(repo) && !repo.split('/').some((part) => part === '.' || part === '..' || part.startsWith('-'));
}

/** A topic the service would take: one line, 1 to topic_max characters. */
export function isTopic(topic, settings) {
  return typeof topic === 'string' && topic.trim().length > 0 && topic.length <= settings.limits.topic_max && !CONTROL.test(topic);
}

/** True when one press could start the task now, as the page's own lists say it. */
export const isPlannable = canStart;

/**
 * True when the task may be named as a set's prerequisite: open, in a repo, the owner's own
 * to do or decide (`actors`, config `proposer.prerequisite_actors`), not plannable and held by no
 * job. Such a task is given to research as text only; no block may cite it.
 */
export function isPrerequisite(task, jobs, actors) {
  return Boolean(task.repo) && task.state === 'open' && actors.includes(task.actor) && !task.can_start && !jobHolding(jobs, task.ref);
}

// A path inside the notes root: relative, no climbing out. The worker checks again.
function notePath(path, settings) {
  if (typeof path !== 'string' || !path || path.length > settings.limits.note_path_max || CONTROL.test(path)) return null;
  if (path.startsWith('/') || path.startsWith('~') || path.includes('\\')) return null;
  if (path.split('/').some((part) => part === '..' || part === '')) return null;
  return path;
}

function taskText(task, ref, words) {
  const lines = [`### ${ref}: ${oneLine(task.title)}`];
  if (oneLine(task.outcome)) lines.push(`${words.outcome_label}: ${task.outcome.trim()}`);
  if (oneLine(task.why)) lines.push(`${words.why_label}: ${task.why.trim()}`);
  const doneWhen = (task.done_when || []).map(oneLine).filter(Boolean);
  if (doneWhen.length) lines.push(`${words.done_when_label}:`, ...doneWhen.map((line) => `- ${line}`));
  const evidence = givenEvidence({ evidence: task.evidence || [] });
  if (evidence.length) lines.push(`${words.evidence_label}:`, ...evidence.map((line) => `- (${words.trust_labels[line.trust]}) ${oneLine(line.text)}`));
  return lines.join('\n');
}

/** The press's key: the topic and what all the plannable tasks say. */
function inputKey(topic, plannable) {
  return sha256Hex(JSON.stringify({ topic: topic.trim(), tasks: plannable.map((task) => [task.ref, task.revision]) }));
}

/**
 * @param {object} args
 * @param {object[]} args.tasks The sources' tasks, from server/source_tasks.js.
 * @param {object[]} args.jobs The service's jobs, for the "already sent" rule.
 * @param {string} args.repo
 * @param {string} args.topic
 * @param {object} args.settings research/config.json.
 * @param {string[]} [args.ticketRefs] The proposer's set: plan exactly these tasks, as
 *   `<source id>:<task ref>`, each of which must be plannable. The other plannable tasks are then
 *   context, and the key is the candidate key. Absent (the press): plan every plannable task.
 * @param {string[]} [args.prerequisiteRefs] The set's prerequisites, as full refs, only with
 *   `ticketRefs`: tasks of the owner's own, written out under their own heading and never plannable.
 * @returns {{ok: true, job: object, over_limit: string[], truncated: boolean} | {ok: false, reason: string}}
 *   `job` is the body for `POST /v1/jobs`. `reason` is `bad_repo`, `bad_topic`, `no_plannable_tasks`,
 *   `not_plannable` (a task of the given set is not plannable or not this repo's), `not_prerequisite`
 *   (a prerequisite is not an open task of the owner's for this repo that no job holds) or
 *   `too_many_prerequisites`.
 */
export function buildResearchOrder({ tasks, jobs, repo, topic, settings, ticketRefs = null, prerequisiteRefs = [] }) {
  if (!isRepoSlug(repo)) return { ok: false, reason: 'bad_repo' };
  if (!isTopic(topic, settings)) return { ok: false, reason: 'bad_topic' };
  const { limits, prompt: words } = settings;
  const cleanTopic = oneLine(topic);

  const open = tasks.filter((task) => task.state === 'open' && sameRepo(task.repo, repo)).sort(byRef);
  const pressable = open.filter((task) => isPlannable(task, jobs));
  let plannableAll = pressable;
  let outOfSet = [];
  if (ticketRefs) {
    const wanted = new Set(ticketRefs);
    plannableAll = pressable.filter((task) => wanted.has(task.ref));
    if (wanted.size && plannableAll.length !== wanted.size) return { ok: false, reason: 'not_plannable' };
    outOfSet = pressable.filter((task) => !plannableAll.includes(task));
  }
  if (!plannableAll.length) return { ok: false, reason: 'no_plannable_tasks' };
  const wantedPrerequisites = new Set(ticketRefs ? prerequisiteRefs : []);
  const prerequisites = open.filter((task) => wantedPrerequisites.has(task.ref)
    && isPrerequisite(task, jobs, settings.proposer.prerequisite_actors));
  if (prerequisites.length !== wantedPrerequisites.size) return { ok: false, reason: 'not_prerequisite' };
  if (prerequisites.length > limits.prerequisite_refs_max) return { ok: false, reason: 'too_many_prerequisites' };
  const plannable = plannableAll.slice(0, limits.ticket_refs_max);
  const overLimit = plannableAll.slice(limits.ticket_refs_max);
  const others = open.filter((task) => !plannableAll.includes(task) && !prerequisites.includes(task));
  let truncated = overLimit.length > 0;

  const ref = (task) => task.ref;
  const reasonFor = (task) => {
    if (overLimit.includes(task)) return settings.context_reasons.over_limit;
    if (outOfSet.includes(task)) return settings.context_reasons.not_in_set;
    if (jobHolding(jobs, task.ref)) return settings.context_reasons.sent;
    return oneLine(task.why_not) || settings.context_reasons.not_ready;
  };
  // The tasks that did not fit come first: they are the closest to being planned.
  let context = [...overLimit, ...others].map((task) => ({
    ref: ref(task),
    line: clip(fill(words.context_line, { ref: ref(task), title: oneLine(task.title), whose: settings.whose_words[task.actor] || '-', reason: reasonFor(task) }), limits.context_line_max, words.cut_marker),
  }));
  if (context.length > limits.context_refs_max) {
    context = context.slice(0, limits.context_refs_max);
    truncated = true;
  }

  // Notes: the plannable tasks' first, then the prerequisites', then the context's, each path once.
  const notes = [];
  const seen = new Set();
  for (const task of [...plannable, ...prerequisites, ...overLimit, ...others]) {
    for (const entry of task.reading || []) {
      const path = notePath(entry && entry.path, settings);
      if (!path || seen.has(path)) continue;
      seen.add(path);
      notes.push({ path, line: clip(fill(words.note_line, { path, why: oneLine(entry.why) }), limits.context_line_max, words.cut_marker) });
    }
  }
  let keptNotes = notes.slice(0, limits.note_paths_max);
  if (keptNotes.length < notes.length) truncated = true;

  // The prompt: framing, plannable tasks (cut to an equal share if they must be), then as much
  // context and as many notes as fit.
  const intro = fill(words.intro.join('\n'), { topic: cleanTopic, repo, source: [...new Set([...plannable, ...prerequisites].map((task) => task.source_name))].join(' and ') });
  const head = [intro, `## ${words.plannable_heading}`].join('\n\n');
  const contextHeading = `## ${words.context_heading}`;
  const notesHeading = `## ${words.notes_heading}`;
  // A set with prerequisites says so under its own heading, with what research must do about
  // them. A set with none has no such section, so its prompt is what it always was.
  const prerequisitesHead = prerequisites.length
    ? [`## ${words.prerequisites_heading}`, words.prerequisites_intro.join('\n')].join('\n\n') : '';
  const fixed = head.length + prerequisitesHead.length + contextHeading.length + notesHeading.length + 16;
  const room = limits.prompt_max - fixed;
  // Plannable tasks and prerequisites are written out in full and share the same room equally.
  const share = Math.floor((room * PLANNABLE_SHARE) / (plannable.length + prerequisites.length)) - 2;
  const written = (task) => {
    const text = taskText(task, ref(task), words);
    if (text.length <= share) return text;
    truncated = true;
    return clip(text, share, words.cut_marker);
  };
  const blocks = plannable.map(written);
  const prerequisiteBlocks = prerequisites.map(written);
  let used = head.length + blocks.reduce((sum, text) => sum + text.length + 2, 0)
    + (prerequisites.length ? prerequisitesHead.length + 2 : 0) + prerequisiteBlocks.reduce((sum, text) => sum + text.length + 2, 0);

  const fit = (items, heading) => {
    const kept = [];
    let size = heading.length + 2;
    for (const item of items) {
      if (used + size + item.line.length + 1 > limits.prompt_max - 2) {
        truncated = true;
        break;
      }
      kept.push(item);
      size += item.line.length + 1;
    }
    if (kept.length) used += size;
    return kept;
  };
  context = fit(context, contextHeading);
  keptNotes = fit(keptNotes, notesHeading);

  const sections = [head, ...blocks];
  if (prerequisites.length) sections.push(prerequisitesHead, ...prerequisiteBlocks);
  if (context.length) sections.push([contextHeading, ...context.map((item) => item.line)].join('\n'));
  if (keptNotes.length) sections.push([notesHeading, ...keptNotes.map((item) => item.line)].join('\n'));

  const job = {
    kind: 'research',
    title: oneLine(fill(settings.title_template, { repo, topic: cleanTopic })).slice(0, limits.title_max),
    prompt: sections.join('\n\n').slice(0, limits.prompt_max),
    repo,
    ticket_refs: plannable.map(ref),
    source_keys: Object.fromEntries(plannable.map(t => [ref(t), t.revision])),
    context_refs: context.map((item) => item.ref),
    note_paths: keptNotes.map((item) => item.path),
    input_key: ticketRefs ? candidateKey(plannableAll, prerequisites) : inputKey(cleanTopic, plannableAll),
  };
  // Only a set that has them carries the field, so every other order is the body it always was.
  if (prerequisites.length) job.prerequisite_refs = prerequisites.map(ref);
  // One base branch for the plan when its tasks agree on one; otherwise the repo's default.
  const branches = new Set(plannable.map((task) => task.base_branch || null));
  if (branches.size === 1 && [...branches][0]) job.base_branch = [...branches][0];
  return { ok: true, job, over_limit: overLimit.map(ref), truncated };
}
