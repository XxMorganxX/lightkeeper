// The open tasks of every connected source, as the queue service holds them (SPEC, Sources and connectors): what
// triage, the research proposer and the research press work from. The service says what may start and
// why not, and which text of each task it is (`revision`), so none of them decides that a second time.
//
import { byFullRef } from '../web/lib/task_links.js';

export { byRef } from '../web/lib/task_links.js';

/**
 * @param {object} client The service client.
 * @param {string} role Whose key asks.
 * @param {{orders?: boolean}} [options] `orders`: with what a run would be given, for each that can start.
 * @returns {Promise<{ok: true, tasks: object[]} | {ok: false, status: number}>}
 */
export async function readSourceTasks(client, role, { orders = false } = {}) {
  const { status, payload } = await client.requestJson({ path: `/v1/sources/tasks${orders ? '?orders=1' : ''}`, role });
  if (status !== 200 || !payload || !Array.isArray(payload.tasks)) return { ok: false, status };
  return { ok: true, tasks: payload.tasks.map(byFullRef) };
}
