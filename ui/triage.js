// Triage (SPEC, Triage): judges what the owner would otherwise approve, send and release by hand,
// and in mode `act` does it for the work it is sure of. It is off until the owner turns it on, and
// while it is off it makes no model call. One process, on the machine that holds the queue.
//
//   node triage.js            a pass every poll_seconds, until SIGTERM
//   node triage.js --once     one pass, then exit
//   node triage.js --preview  judge the tasks that can start and print the verdicts; it reads no
//                             job and writes nothing anywhere
//
// Settings, rubric and prompt: triage/config.json, with the owner's own rules after them. The tasks and what a run would be given are the service's.
// The service and the keys are found in Lightkeeper's own folder. The mode (off, shadow or act) and the daily cap
// are the queue service's, read on every pass: the owner sets act from the page, and the service enforces both.
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { findHome, serviceAddress } from '../lightkeeper/common/home.js';
import { createServiceClient, createKeyFiles } from './server/service_client.js';
import { readConfigs } from './server/owner_settings.js';
import { readSourceTasks } from './server/source_tasks.js';
import { checkoutState, createCallRecorder } from './server/model_calls.js';
import { createClassifier } from './triage/classifier.js';
import { createLedger } from './triage/ledger.js';
import { runPass } from './triage/pass.js';
import { classifierInput, narrowVerdict, rubricText } from './triage/verdict.js';
import { tellPass } from './server/background_pass.js';

const UI_DIR = path.dirname(fileURLToPath(import.meta.url));
// The only variables the classifier's `claude` is given (the worker gives a run the same).
const CLASSIFIER_ENV = ['PATH', 'HOME', 'USER', 'LOGNAME', 'SHELL', 'LANG', 'TMPDIR'];

const log = (line) => process.stdout.write(`${new Date().toISOString()} ${line}\n`);

/** `record` keeps each call in the service before its verdict is used; a preview has none. */
function classifierFor(triage, workDir, record) {
  const env = Object.fromEntries(CLASSIFIER_ENV.filter((name) => process.env[name] !== undefined).map((name) => [name, process.env[name]]));
  return createClassifier(triage.classifier, {
    systemPrompt: rubricText(triage),
    schema: triage.verdict_schema,
    workDir,
    env,
    record,
  });
}

async function preview({ client, triage, classifier }) {
  const read = await readSourceTasks(client, 'triager', { orders: true });
  if (!read.ok) throw new Error(`the tasks of the sources could not be read (status ${read.status})`);
  const items = read.tasks.filter((task) => task.order);
  log(`${items.length} of ${read.tasks.length} tasks can start`);
  for (const task of items) {
    const result = await classifier.classify(classifierInput(task.order, triage.input_template));
    if (!result.ok) {
      log(`${task.ref} classifier failed: ${result.reason}`);
      continue;
    }
    const { decision, note } = narrowVerdict(result.verdict, triage);
    const v = result.verdict;
    log(`${task.ref} ${task.title}\n    -> ${decision}${note ? ` (${note})` : ''}; model said ${v.decision}, ${v.size}, confidence ${v.confidence}, outside effects ${v.outside_effects}, $${result.cost_usd}\n    ${v.reason}`);
  }
}

async function main(argv) {
  const { ui, triage } = readConfigs();
  const home = findHome();
  const keys = createKeyFiles({ triagerFile: home.key_file('triage') });
  const client = createServiceClient({ service: serviceAddress(home), timeoutMs: ui.upstream_timeout_ms, keys });
  const me = await client.requestJson({ path: '/v1/whoami', role: 'triager' });
  if (me.status !== 200 || !me.payload || me.payload.role !== 'triager') throw new Error(`the key in ${keys.fileFor('triager')} is not a key of role triager`);
  if (argv.includes('--preview')) return preview({ client, triage, classifier: classifierFor(triage, home.triage_state) });
  const actor = me.payload.name;
  const recorder = createCallRecorder({ client, role: 'triager', checkout: checkoutState(path.dirname(UI_DIR)) });
  const classifier = classifierFor(triage, home.triage_state, recorder.record);
  const ledger = createLedger({ client, actor, pageLimit: triage.events_page_limit });
  const failures = new Map();
  log(`triage started as ${actor}; ${classifier.model}; mode and daily cap are read from the service each pass`);

  const troubles = [];
  const once = () => runPass({
    trouble: (text) => { troubles.push(text); log(text); },
    client, classifier, ledger, settings: triage, failures,
    now: () => Math.floor(Date.now() / 1000), log,
  });
  if (argv.includes('--once')) return once();

  let stopping = false;
  let wake = null;
  for (const signal of ['SIGTERM', 'SIGINT']) {
    process.on(signal, () => {
      stopping = true;
      if (wake) wake();
    });
  }
  while (!stopping) {
    troubles.length = 0;
    try {
      await once();
    } catch (err) {
      log(`pass failed: ${err.message}`);
      troubles.unshift(err.message);
    }
    await tellPass({ client, role: 'triager', everySeconds: triage.poll_seconds, problem: troubles[0], log });
    await new Promise((resolve) => {
      wake = resolve;
      setTimeout(resolve, triage.poll_seconds * 1000);
    });
  }
  log('triage stopped');
}

main(process.argv.slice(2)).catch((err) => {
  log(`triage could not run: ${err.message}`);
  process.exit(1);
});
