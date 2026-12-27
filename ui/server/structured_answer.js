import { spawn } from 'node:child_process';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { exitReason, stderrTail } from './cli_failure.js';
import { expandHome } from './env_file.js';

// One headless Claude Code call that can only answer: no tools, setting sources, MCP servers,
// slash commands or saved session, in an empty folder that is removed afterwards. It gets a
// short known environment, so no key or token of the app's reaches it; it uses the signed-in CLI.
export async function structuredAnswer(prompt, signal, settings, schema, { expected, folder }) {
  const cwd = await fs.mkdtemp(path.join(os.tmpdir(), folder));
  const args = [
    '-p', '--output-format', 'json',
    '--model', settings.model, '--effort', settings.effort,
    '--tools', '', '--setting-sources', '', '--strict-mcp-config', '--disable-slash-commands',
    '--no-session-persistence', '--max-budget-usd', String(settings.max_budget_usd),
    '--system-prompt', settings.system_prompt.join('\n'), '--json-schema', JSON.stringify(schema),
  ];
  const user = os.userInfo().username;
  const env = { HOME: os.homedir(), USER: user, LOGNAME: user, SHELL: '/bin/sh', LANG: 'en_US.UTF-8',
    TMPDIR: os.tmpdir(), PATH: process.env.PATH || '/usr/bin:/bin:/usr/sbin:/sbin' };
  let timer;
  try {
    return await new Promise((resolve, reject) => {
      const child = spawn(expandHome(settings.claude_bin), args, { cwd, env, signal, killSignal: 'SIGKILL', stdio: ['pipe', 'pipe', 'pipe'] });
      const stop = reason => { child.kill('SIGKILL'); reject(new Error(reason)); };
      timer = setTimeout(() => stop(`timed out after ${settings.timeout_ms} ms`), settings.timeout_ms);
      let size = 0;
      const chunks = [];
      child.stdout.on('data', bytes => {
        size += bytes.length;
        if (size > settings.max_output_bytes) stop('answer too large');
        else chunks.push(bytes);
      });
      const errors = stderrTail(child);
      child.on('error', err => reject(err.name === 'AbortError' ? err : new Error('could not start claude: ' + (err.code || err.message))));
      child.stdin.on('error', () => {}); // A failed launch can also close stdin.
      child.on('close', code => {
        const output = Buffer.concat(chunks).toString('utf8');
        if (code !== 0) return reject(new Error(exitReason(code, output, errors())));
        let answer;
        try { answer = JSON.parse(output); }
        catch { return reject(new Error('claude did not answer JSON')); }
        if (answer?.is_error !== false) return reject(new Error('claude reported an error'));
        if (!answer.structured_output) return reject(new Error('claude answered without ' + expected));
        resolve(answer.structured_output);
      });
      child.stdin.end(prompt);
    });
  } finally {
    clearTimeout(timer);
    await fs.rm(cwd, { recursive: true, force: true });
  }
}
