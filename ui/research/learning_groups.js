// Which learnings go together (SPEC, Learnings). The service says when there is something to compare and gives the
// words; a model with no tools answers only with groups of their numbers; the service checks them, and the owner
// confirms or declines each. Nothing here changes a learning.
//
// The call is not kept with the model calls, which more keys may read than may read learnings: the service keeps
// each pass with the learnings. It never throws for a model that fails; the pass is told and counts.

const CONTROL = /[\u0000-\u001f\u007f\u2028\u2029]/g;
const PATH = '/v1/learnings/grouping';

const fill = (template, values) => String(template).replace(/\{([a-z_]+)\}/g, (_, name) => (values[name] == null ? '' : String(values[name])));
const oneLine = (text) => String(text == null ? '' : text).replace(CONTROL, ' ').replace(/\s+/g, ' ').trim();

/** Each learning as one JSON line, so that its words stay inside a string. */
export function groupingInput(learnings, settings) {
  const lines = learnings.map(({ n, state, scope, project, learning }) => JSON.stringify({ n, state, scope, project, rule: oneLine(learning).slice(0, settings.text_max) }));
  return fill(settings.input_template.join('\n'), { learnings: lines.join('\n') });
}

/**
 * @param {object} options
 * @param {object} options.client The service, with the researcher key.
 * @param {object} options.settings research/config.json `learning_groups`.
 * @param {(text: string) => Promise<{ok: boolean, answer?: object, cost_usd?: number, reason?: string}>} options.ask The model.
 */
export async function groupingPass({ client, settings, ask, log, preview = false, now = Date.now }) {
  if (!settings.enabled) return;
  const read = await client.requestJson({ path: PATH, role: 'researcher' });
  // 404: a service from before this call.
  if (read.status !== 200 || !read.payload?.due) return;
  const { learnings } = read.payload;
  const started = now();
  const result = await ask(groupingInput(learnings, settings));
  const groups = result.ok && Array.isArray(result.answer?.groups) ? result.answer.groups : [];
  if (preview) {
    for (const group of groups) log(`${group.relation}: ${(group.learnings || []).map((n) => `LN-${n}`).join(', ')}`);
    return;
  }
  const body = { given: learnings.map((one) => one.n), groups, ok: result.ok, reason: result.ok ? null : oneLine(result.reason).slice(0, settings.reason_max) || 'no answer',
    model: settings.model.model, cost_usd: result.cost_usd ?? null, duration_ms: Math.max(0, now() - started) };
  const answer = await client.request({ method: 'POST', path: PATH, role: 'researcher', body: JSON.stringify(body) });
  if (answer.status !== 201) throw new Error(`the service did not take the pass (status ${answer.status})`);
  log(fill(settings.words.done, { count: learnings.length, groups: groups.length }));
}
