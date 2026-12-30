// The research proposer: for the repos the owner watches, a cheaper model on their
// subscription suggests which plannable tasks might be researched together, and code adds a
// read-only research job for each set not yet evaluated. One process, on the machine that
// holds the queue.
//
//   node research.js            a pass every proposer.propose_every_minutes, until SIGTERM
//   node research.js --once     one pass, then exit
//   node research.js --preview  one pass that asks the model, says what it would do, and adds
//                               and records nothing
//
// With the setting learnings.group it also asks which learnings go together (research/learning_groups.js).
//
// It also draws the plans that wait for the owner, when the setting page.draw_plans is on
// (research/visual_reports.js): a file beside the page, which the page shows once it is there.
//
// It holds one key, role `researcher`, which the service lets add only research jobs, only for
// a watched repo, at most research_auto_daily_max a day, record proposals, and compare learnings. Revoking it stops
// the proposer at once. It reads the tasks of your sources from the service. The model has no tools
// and is given task text only.
//
// Settings and words: research/config.json, with the owner's settings in them.
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { findHome, serviceAddress } from '../lightkeeper/common/home.js';
import { createServiceClient, createKeyFiles } from './server/service_client.js';
import { checkoutState, createCallRecorder } from './server/model_calls.js';
import { readConfigs } from './server/owner_settings.js';
import { visualReports } from './research/visual_reports.js';
import { createGrouper } from './research/grouper.js';
import { createAsk, createProposer } from './research/proposer.js';
import { groupingPass } from './research/learning_groups.js';
import { runProposePass } from './research/watch.js';
import { tellPass } from './server/background_pass.js';

const UI_DIR = path.dirname(fileURLToPath(import.meta.url));

// The only variables the proposer's `claude` is given (as triage's classifier).
const PROPOSER_ENV = ['PATH', 'HOME', 'USER', 'LOGNAME', 'SHELL', 'LANG', 'TMPDIR'];

const log = (line) => process.stdout.write(`${new Date().toISOString()} ${line}\n`);

function fill(template, values) {
  return String(template).replace(/\{([a-z_]+)\}/g, (_, name) => (values[name] == null ? '' : String(values[name])));
}

async function main(argv) {
  const { ui, research } = readConfigs();
  const preview = argv.includes('--preview');

  const home = findHome();
  const keys = createKeyFiles({ researcherFile: home.key_file('research') });
  const client = createServiceClient({ service: serviceAddress(home), timeoutMs: ui.upstream_timeout_ms, keys });
  const me = await client.requestJson({ path: '/v1/whoami', role: 'researcher' });
  if (me.status !== 200 || !me.payload || me.payload.role !== 'researcher') throw new Error(`the key in ${keys.fileFor('researcher')} is not a key of role researcher`);

  const env = Object.fromEntries(PROPOSER_ENV.filter((name) => process.env[name] !== undefined).map((name) => [name, process.env[name]]));
  // Every model call is kept in the service before its answer is used; a preview keeps none.
  const recorder = preview ? null : createCallRecorder({ client, role: 'researcher', checkout: checkoutState(path.dirname(UI_DIR)) });
  const context = { workDir: home.research_state, env, record: recorder ? recorder.record : undefined };
  // Groups made in code and reviewed by the model, or (`model`) sets the model composes itself.
  const proposer = research.proposer.composer === 'groups'
    ? createGrouper(research.proposer, research.grouping, context)
    : createProposer(research.proposer, context);

  const drawing = research.visual_reports.enabled && !preview
    ? visualReports({ client, role: 'researcher', settings: research.visual_reports, directory: home.visual_reports, log }) : null;

  // Its calls are kept by the learnings, not with the model calls (research/learning_groups.js).
  const grouping = research.learning_groups;
  const askGroups = createAsk(grouping.model, { systemPrompt: grouping.system_prompt.join('\n'), schema: grouping.answer_schema, workDir: context.workDir, env });
  const once = async () => {
    await runProposePass({ client, proposer, settings: research, now: () => Math.floor(Date.now() / 1000), log, preview });
    await groupingPass({ client, settings: grouping, ask: askGroups, log, preview });
  };
  if (preview) {
    log(research.messages.preview_started);
    return once();
  }
  if (argv.includes('--once')) {
    await once();
    return drawing?.scan();
  }

  log(fill(research.messages.started, { actor: me.payload.name, model: proposer.model, minutes: research.proposer.propose_every_minutes }));
  let stopping = false;
  let wake = null;
  let drawTimer;
  if (drawing) {
    log(research.messages.draws_plans);
    drawTimer = setInterval(drawing.scan, research.visual_reports.look_every_seconds * 1000);
    void drawing.scan();
  }
  for (const signal of ['SIGTERM', 'SIGINT']) {
    process.on(signal, () => {
      stopping = true;
      clearInterval(drawTimer);
      drawing?.stop();
      if (wake) wake();
    });
  }
  while (!stopping) {
    let problem;
    try {
      await once();
    } catch (err) {
      problem = err.message;
      log(fill(research.messages.pass_failed, { detail: err.message }));
    }
    await tellPass({ client, role: 'researcher', everySeconds: research.proposer.propose_every_minutes * 60, problem, log });
    await new Promise((resolve) => {
      wake = resolve;
      setTimeout(resolve, research.proposer.propose_every_minutes * 60 * 1000);
    });
  }
  log(research.messages.stopped);
}

main(process.argv.slice(2)).catch((err) => {
  log(`the research proposer could not run: ${err.message}`);
  process.exit(1);
});
