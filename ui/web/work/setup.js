// What the pages about setting up share: the commands to copy, where a program finds the service, and the
// dialog that makes a key.
import { reportFailure } from '../core/connection.js';
import { parts, state } from '../core/state.js';
import { api } from '../lib/api.js';
import { createCommands } from '../lib/commands.js';
import { createKeyDialog } from '../lib/key_dialog.js';

const PORT = 8747; // As shipped (lightkeeper/settings/schema.json), and what the programs in examples/ call unless they are told.

export const heldRepos = () => [...new Set(state.workers.flatMap((worker) => (Array.isArray(worker.repos) ? worker.repos : [])))].sort();

export function setUpSetup() {
  const here = { machine: null, joined: null, port: PORT, keys_folder: '', ...state.config.here };
  const address = `http://127.0.0.1:${here.port ?? PORT}`;
  const command = createCommands(state.config.commands, { elsewhere: address.endsWith(`:${PORT}`) ? '' : `LIGHTKEEPER_URL=${address} ` });
  parts.setup = { here, command, address, closed: here.port === null, promise: state.config.page.promise,
    keyDialog: createKeyDialog({ api, command, address, repos: heldRepos, onError: reportFailure }) };
}
