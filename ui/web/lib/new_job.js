// Adding a job by hand (SPEC, The page). "Save on hold" says so to the service, so nothing releases it by
// itself. "Create and run" adds the job and then releases it with the same press, as Release would.
//
// Adding and releasing are two writes. Once the job is added the form is done, even if the release fails.
// A job the check before a run holds is never released from here.
export async function createJob(api, fields, run) {
  const job = await api.addJob(run ? fields : { ...fields, manual_release: true });
  if (!run || job.status !== 'held' || job.preflight?.held) return { job };
  try {
    return { job: await api.act(job.id, 'release', {}) };
  } catch (error) {
    return { job, releaseError: error };
  }
}

/** What to say when the form is done. */
export function addedWords({ job, releaseError }, run) {
  if (releaseError) return 'Added, but the release is not confirmed. Open the job to see whether it is queued.';
  if (job.preflight?.held) return 'Added. The check before a run holds it.';
  if (job.status === 'held') return 'Saved on hold. It runs when you release it.';
  return run ? 'Added and queued.' : 'Added.';
}
