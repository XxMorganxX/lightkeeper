// Jobs, and what their runs left.
import { call, jobPath } from '../call.js';

export default {
  assessment: id => call(jobPath(id) + '/plan_assessment'),
  packet: id => call(jobPath(id) + '/review_packet'),
  nodeTranscript: (id, attempt, round, seq) => call(jobPath(id) + '/transcript?' +
    new URLSearchParams({ attempt, round, seq }), { as: 'text' }),
  preflight: id => call(jobPath(id) + '/preflight'),
  finalReports: id => call(jobPath(id) + '/final_reports'),
  finalReport: (id, attempt, round) => call(jobPath(id) + '/final_reports/' + attempt + '/' + round),
  jobs: () => call('/api/v1/jobs?view=today').then((r) => r.jobs || []),
  job: (id) => call(jobPath(id)).then((r) => r.job),
  /** The result at one commit: `{result, branch, current, ways, default_how}`. */
  result: (id, headSha) => call(`${jobPath(id)}/result?head_sha=${encodeURIComponent(headSha)}`),
  transcripts: (id) => call(`${jobPath(id)}/transcripts`).then((r) => r.transcripts || []),
  transcript: (id, attempt, round) => call(`${jobPath(id)}/transcript?attempt=${Number(attempt)}&round=${Number(round)}`, { as: 'text' }),
  /** Live output of one round from byte `after`: `{attempt, round, after, next, size, text, source, running}`. */
  live: (id, attempt, round, after, seq) => call(`${jobPath(id)}/live?attempt=${Number(attempt)}&round=${Number(round)}&after=${Number(after)}` +
    (seq ? '&seq=' + Number(seq) : '')),
  /** Every session at work and how it is going, and which waiting jobs are being checked: `{now, sessions, checks}`. */
  sessions: () => call('/api/v1/sessions'),
  /** What is not right about a merge of this job: `{head_sha, concerns}` (SPEC, Results and delivery). */
  mergeConcerns: (id) => call(`${jobPath(id)}/merge_concerns`),
  addJob: (fields) => call('/api/v1/jobs', { method: 'POST', body: fields }).then((r) => r.job),
  act: (id, action, body = {}) => call(`${jobPath(id)}/${action}`, { method: 'POST', body }).then((r) => r.job),
  /** Sessions for merges that failed, one on each machine that has the work (SPEC, Results and delivery):
   * `{jobs, handed, left_out}`. */
  startFix: (jobIds) => call('/api/v1/fixes', { method: 'POST', body: { job_ids: jobIds } }),
};
