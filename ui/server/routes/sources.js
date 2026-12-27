// Task sources (SPEC, Sources and connectors): the tasks other software sends, and the owner's decisions on them. The
// service holds the tasks. A connector's own calls (sync, withdraw, news, status) are not here: they need a
// key of the source, which this page never has.
import { FLAG, SOURCE_ID, TASK_REF } from './values.js';

const read = { GET: { role: 'approver', query: {} } };
const press = { POST: { role: 'approver', query: {}, body: true } };
const ONE = `^/v1/sources/(${SOURCE_ID})`;
const TASK = `${ONE}/tasks/(${TASK_REF})`;
const taskPath = (id, ref) => `/v1/sources/${id}/tasks/${ref}`;

export default [
  { pattern: /^\/v1\/sources$/, build: () => '/v1/sources', methods: read },
  // `closed` adds the tasks that are over, so work done for one can still be named by its title.
  { pattern: /^\/v1\/sources\/tasks$/, build: () => '/v1/sources/tasks', methods: { GET: { role: 'approver', query: { closed: FLAG } } } },
  { pattern: new RegExp(`${ONE}/(settings|remove)$`), build: (id, verb) => `/v1/sources/${id}/${verb}`, methods: press },
  { pattern: new RegExp(`${TASK}$`), build: taskPath, methods: read },
  // Each names the text that was read by its revision: the service refuses one for another text.
  { pattern: new RegExp(`${TASK}/(approve|decline|finish|close_done)$`), build: (id, ref, verb) => `${taskPath(id, ref)}/${verb}`, methods: press },
];
