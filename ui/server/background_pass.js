// Tells the service how a pass of triage or the research proposer went, so a process that keeps
// failing is on Needs attention and not only in a log. It never throws: it must not be one more way to fail.
const PROBLEM_MAX = 1000;

export async function tellPass({ client, role, everySeconds, problem, log }) {
  const body = { every_seconds: Math.max(1, Math.round(everySeconds)) };
  if (problem) body.problem = String(problem).slice(0, PROBLEM_MAX);
  try {
    const answer = await client.request({ method: 'POST', path: '/v1/background_passes', role, body: JSON.stringify(body) });
    // 404: a service from before this call. It has no list to put it on.
    if (answer.status !== 200 && answer.status !== 404) log(`could not report this pass (status ${answer.status})`);
  } catch (err) {
    log(`could not report this pass: ${err.message}`);
  }
}
