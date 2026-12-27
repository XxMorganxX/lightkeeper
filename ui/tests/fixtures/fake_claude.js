#!/usr/bin/env node
// Stands in for `claude -p` in the triage classifier's tests. It writes what it was given (argv,
// stdin, cwd, environment names) to FAKE_CLAUDE_RECORD and answers as FAKE_CLAUDE_MODE says.
import fs from 'node:fs';

let stdin = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', (chunk) => { stdin += chunk; });
process.stdin.on('end', () => {
  fs.writeFileSync(process.env.FAKE_CLAUDE_RECORD, JSON.stringify({ argv: process.argv.slice(2), stdin, cwd: process.cwd(), env: Object.keys(process.env).sort() }));
  const verdict = { decision: 'run', confidence: 0.9, size: 'small', outside_effects: false, reason: 'A clear small fix.' };
  const mode = process.env.FAKE_CLAUDE_MODE;
  if (mode === 'hang') { setTimeout(() => {}, 60_000); return; }
  if (mode === 'exit') { process.stderr.write('not logged in'); process.exit(1); }
  if (mode === 'garbage') { process.stdout.write('not json'); return; }
  if (mode === 'error') { process.stdout.write(JSON.stringify({ type: 'result', is_error: true, result: 'budget exceeded' })); return; }
  if (mode === 'bad_verdict') { process.stdout.write(JSON.stringify({ type: 'result', is_error: false, structured_output: { decision: 'merge' } })); return; }
  process.stdout.write(JSON.stringify({ type: 'result', is_error: false, total_cost_usd: 0.011, structured_output: verdict }));
});
