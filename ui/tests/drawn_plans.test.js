// research.js as `lightkeeper up` runs it, with page.draw_plans on: the drawing is there for the page, in any
// browser. The service and claude are stand-ins.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import fs from 'node:fs/promises';
import http from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';
import { findHome } from '../../lightkeeper/common/home.js';
import { visualReports } from '../research/visual_reports.js';

const RESEARCH = fileURLToPath(new URL('../research.js', import.meta.url));
const ID = 'jb_0123456789ab';
const SHA = 'c'.repeat(64);
const answers = { gap: 'Missing', todo: 'Add checks', impact: 'New support', owner: 'Check', risk: 'Potential failure' };
const DRAWING = {
  brief: { title: 'One change', relationship: 'single', why: 'One outcome', evidence: 'Read only', ...answers },
  scenes: [{ run: 1, title: 'Change', model: 'relations', ...answers, unknown: 'Unclear', inaction: 'Risk remains', recovery: 'Unknown', unchanged: 'Other jobs', tasks: [],
    parts: ['Tests', 'Tool'].map((label) => ({ label, role: 'A short role', kind: 'tool', detail: 'A change in behavior' })),
    edges: [{ direction: 'out', state: 'added', verb: 'checks', delta: 'On each push', before: 'Checks run manually.', after: 'A push starts the checks.' }] }],
};

async function lightkeeper(t, settings) {
  const folder = await fs.mkdtemp('/tmp/lkw.');   // a socket's path has to be short
  t.after(() => fs.rm(folder, { recursive: true, force: true }));
  const environment = { PATH: `${folder}/bin:${process.env.PATH}`, HOME: folder, LIGHTKEEPER_HOME: `${folder}/home` };
  const home = findHome(environment);
  const write = async (file, text, mode = 0o600) => {
    await fs.mkdir(path.dirname(file), { recursive: true, mode: 0o700 });
    await fs.writeFile(file, text, { mode });
  };
  await write(home.key_file('research'), `LIGHTKEEPER_KEY=lk_${'0'.repeat(64)}\n`);
  await write(path.join(environment.LIGHTKEEPER_HOME, 'settings', 'settings.json'), JSON.stringify({ version: 1, ...settings }));
  await write(`${folder}/bin/claude`, `#!${process.execPath}\nrequire('fs').appendFileSync(${JSON.stringify(`${folder}/asked`)}, 'x');\n`
    + `console.log(${JSON.stringify(JSON.stringify({ is_error: false, structured_output: DRAWING }))});\n`, 0o755);
  const said = {
    '/v1/whoami': { name: 'desk-research', role: 'researcher' },
    '/v1/jobs?status=reported': { jobs: [{ id: ID, kind: 'research', status: 'reported', repo: 'octo/demo' }] },
    [`/v1/jobs/${ID}/research_report`]: { sha256: SHA, report: { summary: 'One change', blocks: [{ title: 'Add checks', tickets: [] }] } },
    '/v1/research/watches': { watches: [], auto_daily_max: 3 },
  };
  const service = http.createServer((req, res) => {
    const answer = said[req.url];
    res.writeHead(answer ? 200 : 404, { 'content-type': 'application/json' });
    res.end(JSON.stringify(answer || { error: { code: 'not_found', message: 'No such call.' } }));
  });
  await fs.mkdir(path.dirname(home.service_socket), { recursive: true });
  await new Promise((resolve) => service.listen(home.service_socket, resolve));
  t.after(() => { service.closeAllConnections(); service.close(); });
  const once = () => promisify(execFile)(process.execPath, [RESEARCH, '--once'], { env: environment });
  const asked = () => fs.readFile(`${folder}/asked`, 'utf8').then((text) => text.length, () => 0);
  return { once, asked, drawing: () => visualReports({ directory: home.visual_reports }).read(ID, SHA) };
}

test('a_plan_that_waits_is_drawn_once_when_the_owner_wants_it', async (t) => {
  const { once, asked, drawing } = await lightkeeper(t, { page: { draw_plans: true } });
  await once();
  assert.equal((await drawing()).brief.title, 'One change');
  await once();
  assert.equal(await asked(), 1);
});

test('nothing_is_drawn_unless_it_is_switched_on', async (t) => {
  const { once, asked, drawing } = await lightkeeper(t, {});
  await once();
  assert.equal(await drawing(), null);
  assert.equal(await asked(), 0);
});
