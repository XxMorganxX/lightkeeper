// A job's own page. What is on it is in lib/lantern.js.
import { refreshSoon } from '../core/board.js';
import { endSession } from '../core/connection.js';
import { parts, state, taskByRef } from '../core/state.js';
import { contextFor, machineOnline } from '../work/job_context.js';
import { discussButton } from '../work/talks.js';
import { byId } from '../lib/dom.js';
import { createLanternRoom } from '../lib/lantern.js';

function setUp() {
  parts.lantern = createLanternRoom({
    container: byId('lantern-job'),
    emptyNode: byId('lantern-empty'),
    pageConfig: state.config,
    onJobChanged: () => refreshSoon({ tasks: true }),
    onSessionEnded: endSession,
    contextFor,
    taskNow: taskByRef,
    machineOnline,
    isBusy: (jobId) => parts.batch.holds(`job:${jobId}`) || state.merging.has(jobId),
    afterRefusedMerge: (jobId) => parts.attention.afterRefusedMerge(jobId),
    act: parts.starts.act,
    discussButton,
  });
}

export default {
  name: 'job',
  screen: 'job-page',
  address: /^#job=(jb_[0-9a-f]{12})$/,
  setUp,
  arrive: (id) => parts.lantern.show(id),
  draw: () => parts.lantern?.redraw(),
};
