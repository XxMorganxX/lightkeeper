// Why a `claude` call failed, in one short line for a log or the trace. Triage's classifier,
// the research proposer and the visual report run the CLI with its stderr unread; "claude exited 1" alone does not
// say whether it was the sign-in, a flag or the model.

const DETAIL_MAX = 200;

function oneLine(text) {
  return String(text).replace(/[\u0000-\u001f\u007f-\u009f]+/g, ' ').replace(/\s+/g, ' ').trim().slice(0, DETAIL_MAX);
}

/** What the CLI said about its failure: its JSON answer's error text, else stderr's last line. */
export function failureDetail(stdout, stderr) {
  try {
    const answer = JSON.parse(stdout);
    if (answer && answer.is_error === true && typeof answer.result === 'string' && answer.result.trim()) return oneLine(answer.result);
  } catch { /* not JSON: use stderr */ }
  const lines = String(stderr || '').split('\n').map((line) => line.trim()).filter(Boolean);
  return lines.length ? oneLine(lines[lines.length - 1]) : '';
}

export function exitReason(code, stdout, stderr) {
  const detail = failureDetail(stdout, stderr);
  return detail ? `claude exited ${code}: ${detail}` : `claude exited ${code}`;
}

/** Keeps the end of a child's stderr, bounded, for `failureDetail`. */
export function stderrTail(child, maxBytes = 4096) {
  let tail = '';
  child.stderr.on('data', (chunk) => { tail = (tail + chunk.toString('utf8')).slice(-maxBytes); });
  return () => tail;
}
