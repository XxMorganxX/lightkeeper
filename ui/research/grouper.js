// Groups made in code, reviewed by a model. The proposer's contract, with
// the composing taken away from the model:
//
//   createGrouper(settings, grouping, context, [{ask}]) -> { model, propose({repo, tasks, prerequisites, evaluated, researchedKeys, keyOf, reviewed}) }
//   propose(...) -> Promise<{ok: true, candidates, vetoed, dropped, cost_usd, failures?} | {ok: false, reason, failures}>, never throws
//
// Code decides who is in a group (`web/lib/task_groups.js`). The model is shown one group and
// what binds it and answers two things: is this one initiative, and what is its headline. It
// cannot add, remove or move a task; its answer is held to that shape here. A group it judges
// not coherent comes back under `vetoed`, once, for the pass to record. Verdicts are remembered
// by key while the process runs, so a group is asked about once until a task in it is rewritten
// (the key covers the task text). A review that fails drops only its group, which is tried again
// on a later pass, at most `review.max_attempts_per_group` times until the group's text changes.
//
// `settings` is research/config.json `proposer` (the model, the caps, `review`); `grouping` is
// its `grouping`.
import { createAsk } from './proposer.js';
import { groupTasks } from '../web/lib/task_groups.js';

const CONTROL = /[\u0000-\u001f\u007f]/g;

function fill(template, values) {
  return String(template).replace(/\{([a-z_]+)\}/g, (_, name) => (values[name] == null ? '' : String(values[name])));
}

function oneLine(text) {
  return String(text == null ? '' : text).replace(CONTROL, ' ').replace(/\s+/g, ' ').trim();
}

function clip(text, max, marker) {
  if (text.length <= max) return text;
  return `${text.slice(0, Math.max(0, max - marker.length - 1))} ${marker}`.slice(0, max);
}

/** What the reviewer is given for one group: its tasks as JSON lines and what binds them, in counts. */
export function reviewInput({ repo, group, plannable, prerequisites }, settings) {
  const cut = settings.words.cut_marker;
  const line = (task, whose) => JSON.stringify({
    ref: task.ref,
    whose,
    title: clip(oneLine(task.title), settings.task_text_max, cut),
    text: clip(oneLine([task.outcome, task.why].filter(Boolean).join(' ')), settings.task_text_max, cut),
  });
  const binds = group.binds.map((bind) => fill(settings.review.bind_line, { count: bind.refs.length, kind: bind.kind }));
  return fill(settings.review.input_template.join('\n'), {
    repo,
    tasks: [...plannable.map((task) => line(task, 'agent')), ...prerequisites.map((task) => line(task, 'owner'))].join('\n'),
    binds: [...new Set(binds)].join('\n'),
  });
}

/** Holds the reviewer's answer to its shape. Null when it is not a verdict. */
export function checkVerdict(answer, settings) {
  if (!answer || typeof answer !== 'object' || typeof answer.coherent !== 'boolean' || typeof answer.headline !== 'string') return null;
  const headline = clip(oneLine(answer.headline), settings.reason_max, settings.words.cut_marker);
  if (answer.coherent && !headline) return null;
  return { coherent: answer.coherent, headline: headline || settings.review.no_reason };
}

/**
 * @param {object} settings research/config.json `proposer`.
 * @param {object} grouping research/config.json `grouping`.
 * @param {{workDir?: string, env?: object}} context Where and with what environment the CLI runs.
 * @param {{ask?: Function}} [override] A stand-in for the model, for tests.
 */
export function createGrouper(settings, grouping, context, { ask } = {}) {
  const askModel = ask || createAsk(settings.model, {
    systemPrompt: settings.review.system_prompt.join('\n'),
    schema: settings.review.answer_schema,
    workDir: context.workDir,
    env: context.env || {},
    // Every review is kept in the service before its verdict is used, as every proposer call is.
    record: context.record,
  });
  const verdicts = new Map();
  // Failed reviews by the same key, kept while the process runs, like the verdicts.
  const attempts = new Map();
  const limit = settings.review.max_attempts_per_group;

  return {
    model: settings.model.model,
    async propose({ repo, tasks, prerequisites = [], evaluated = [], researchedKeys = [], keyOf, reviewed = new Set() }) {
      const plannableByRef = new Map(tasks.map((task) => [task.ref, task]));
      const prerequisiteByRef = new Map(prerequisites.filter((task) => !plannableByRef.has(task.ref)).map((task) => [task.ref, task]));
      // Every key a research job has, not only the sets cut to fit the prompt: a group researched
      // long ago would otherwise come back as a candidate, and be skipped and recorded, every pass.
      const researched = new Set([...researchedKeys, ...evaluated.map((set) => set.key)].filter(Boolean));
      const { groups } = groupTasks([...plannableByRef.values(), ...prerequisiteByRef.values()], { ...grouping, max_size: settings.max_set_size });

      const candidates = [];
      const vetoed = [];
      const failures = [];
      let calls = 0;
      let dropped = 0;
      let cost = null;
      for (const group of groups) {
        const mine = group.refs.filter((ref) => plannableByRef.has(ref));
        const theirs = group.refs.filter((ref) => prerequisiteByRef.has(ref));
        // Nothing an agent could run, or too few tasks in all: a group for the map, not for research.
        if (mine.length < settings.min_plannable || group.refs.length < settings.min_set_size) {
          dropped += 1;
          continue;
        }
        const groupTasksOf = mine.map((ref) => plannableByRef.get(ref));
        const groupPrerequisites = theirs.map((ref) => prerequisiteByRef.get(ref));
        const key = keyOf ? keyOf(groupTasksOf, groupPrerequisites) : group.id;
        if (researched.has(key)) continue;
        if (candidates.length >= settings.max_candidates_per_pass) {
          dropped += 1;
          continue;
        }
        let verdict = verdicts.get(key);
        const fresh = !verdict;
        if (fresh) {
          const attempt = (attempts.get(key) || 0) + 1;
          // `reviewed`: two watches of one repository must not spend two attempts in one pass.
          if (attempt > limit || reviewed.has(key)) continue;
          // A review that fails costs a call as one that is kept does.
          if (calls >= settings.max_candidates_per_pass) {
            dropped += 1;
            continue;
          }
          reviewed.add(key);
          calls += 1;
          let result;
          try {
            result = await askModel(reviewInput({ repo, group, plannable: groupTasksOf, prerequisites: groupPrerequisites }, settings));
          } catch (err) {
            result = { ok: false, reason: err?.message };
          }
          if (typeof result?.cost_usd === 'number') cost = (cost || 0) + result.cost_usd;
          verdict = result?.ok ? checkVerdict(result.answer, settings) : null;
          if (!verdict) {
            const why = result?.ok ? 'the reviewer did not answer with a verdict' : result?.reason;
            attempts.set(key, attempt);
            failures.push({ tasks: group.refs, reason: clip(oneLine(why) || 'no answer', settings.reason_max, settings.words.cut_marker), attempt, limit });
            continue;
          }
          attempts.delete(key);
          verdicts.set(key, verdict);
        }
        const set = { tasks: mine, prerequisites: theirs, reason: verdict.headline };
        if (verdict.coherent) candidates.push(set);
        else if (fresh) vetoed.push(set);
      }
      const failed = failures.length ? { failures } : {};
      if (failures.length && !candidates.length && !vetoed.length) return { ok: false, reason: failures[0].reason, ...failed };
      return { ok: true, candidates, vetoed, dropped, cost_usd: cost, ...failed };
    },
    /** Drops a remembered verdict, when the pass could not record it. */
    forget(key) {
      verdicts.delete(key);
    },
  };
}
