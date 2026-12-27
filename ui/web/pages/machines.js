// The Machines page: #machines, or #machine=<name> for one of them.
import { reportFailure } from '../core/connection.js';
import { renderAll } from '../core/draw.js';
import { parts, state } from '../core/state.js';
import { toast } from '../core/toast.js';
import { api } from '../lib/api.js';
import { byId } from '../lib/dom.js';
import { addMachineDialog, machineCards, machinesWords, preferredRows } from '../lib/machines_page.js';
import { morphChildren } from '../lib/reconcile.js';

async function preferMachine(repo, machine) {
  try {
    state.preferred = await api.preferMachine(repo, machine);
    toast(machine ? `${repo} is worked on by ${machine} when it can.` : `${repo} has no preferred machine.`);
  } catch (err) {
    byId('machine-preferred-list').replaceChildren(); // drawn again with what is true, not what was picked
    reportFailure(err);
  }
  renderAll();
}

function draw() {
  if (state.screen !== 'machines') return;
  byId('machines-about').textContent = state.boardLoaded ? machinesWords(state.workers) : '';
  morphChildren(byId('machine-cards'), machineCards(state.workers, state.jobs, state.boardLoaded, parts.setup));
  const rows = preferredRows(state.workers, state.preferred, preferMachine);
  byId('machine-preferred').hidden = !rows.length;
  morphChildren(byId('machine-preferred-list'), rows);
}

function setUp() {
  byId('add-machine').addEventListener('click', () => {
    const dialog = addMachineDialog({ ...parts.setup, machines: state.workers.map((worker) => worker.machine) });
    document.body.append(dialog);
    dialog.showModal();
  });
}

export default {
  name: 'machines',
  address: /^#machine(?:s|=([A-Za-z0-9._-]{1,64}))$/,
  arrive: (machine) => { state.machinePage = machine; },
  shown: (machine) => { if (machine) byId('machine-cards').querySelector(`[data-key="card:${machine}"]`)?.scrollIntoView({ block: 'nearest' }); },
  setUp,
  draw,
};
