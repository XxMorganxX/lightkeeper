// Research and plans.
import { call, jobPath } from '../call.js';

export default {
  /** Research now: the server builds the order from every source's tasks for the repo. `{job, released}`. */
  research: ({ repo, topic }) => call('/research', { method: 'POST', body: { repo, topic } }),
  /** Approve plan: approves every task it cites and queues one job per block, or does nothing at all. `sha256`
   * names the report
   * that was on screen, so a newer report is never approved unread. `{job, jobs}`. */
  approvePlan: (jobId, sha256, picked = null) => call(`${jobPath(jobId)}/approve_plan`, { method: 'POST', body: { sha256, ...picked } }),
  visualReport: (id, sha) => call(`/research/${encodeURIComponent(id)}/visual/${encodeURIComponent(sha)}`),
  /** A research job's stored report: `{report, attempt, sha256, stored_at}`. */
  researchReport: (id) => call(`${jobPath(id)}/research_report`),
  checkReport: (id) => call(`${jobPath(id)}/check_report`),
  /** The watch list: `{watches, auto_daily_max}`. */
  watches: () => call('/api/v1/research/watches'),
  addWatch: ({ repo, topic }) => call('/api/v1/research/watches', { method: 'POST', body: { repo, topic } }).then((r) => r.watch),
  removeWatch: (id) => call(`/api/v1/research/watches/${encodeURIComponent(String(id))}/remove`, { method: 'POST', body: {} }).then((r) => r.watch),
};
