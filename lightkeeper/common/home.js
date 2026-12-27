// Where everything is, for the page: the same list as `paths.py`, which says what each one is for.
// `cases.json` holds both to it.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

export const HOME_VARIABLE = 'LIGHTKEEPER_HOME';
export const DEFAULT_HOME = '~/.lightkeeper';

const PLACES = {
  settings: 'settings',
  state: 'state',
  work: 'work',
  code: 'code',
  identity_file: 'state/identity.json',
  settings_folder_file: 'state/settings-folder',
  installation_file: 'state/installation',
  owner_file: 'state/owner',
  code_file: 'state/code.json',
  logs: 'state/logs',
  keys: 'state/keys',
  issued_keys: 'state/keys/issued',
  service_socket: 'state/service/queue.sock',
  forwarded_socket: 'state/queue.sock',
  page_state: 'state/page',
  page_socket: 'state/page/page.sock',
  refusals_file: 'state/page/refusals.jsonl',
  visual_reports: 'state/page/visual-reports',
  triage_state: 'state/page/triage',
  research_state: 'state/page/research',
};
const FILE_NAME = /^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$/;

/** The path with `~` filled in. One that depends on the folder a program was started in is refused. */
export function wholePath(text, what) {
  const filled = text === '~' || text.startsWith('~/') ? os.homedir() + text.slice(1) : text;
  if (!filled.startsWith('/') || filled.includes('\0')) {
    throw new Error(`${what} must be a whole path, such as /srv/lightkeeper or ~/lightkeeper`);
  }
  const plain = path.posix.normalize(filled);
  return plain.length > 1 && plain.endsWith('/') ? plain.slice(0, -1) : plain;
}

/** The path with every link in it followed, as far as it exists, like Python's `realpath`. */
export function realPath(text) {
  let rest = '';
  let head = text;
  for (;;) {
    try {
      return path.join(fs.realpathSync(head), rest);
    } catch (error) {
      if (error.code !== 'ENOENT' || head === path.dirname(head)) throw error;
      rest = path.join(path.basename(head), rest);
      head = path.dirname(head);
    }
  }
}

/** Every place under LIGHTKEEPER_HOME that the page uses, by the names `paths.py` gives them. */
export function findHome(environment = process.env) {
  const root = realPath(wholePath(environment[HOME_VARIABLE] || DEFAULT_HOME, HOME_VARIABLE));
  const home = { root };
  for (const [name, place] of Object.entries(PLACES)) home[name] = path.join(root, place);
  const keyFile = (folder) => (name) => {
    if (typeof name !== 'string' || !FILE_NAME.test(name)) throw new Error("a key's file is named with letters, digits, dots, - and _ only");
    return path.join(folder, `${name}.env`);
  };
  home.key_file = keyFile(home.keys);
  home.issued_key_file = keyFile(home.issued_keys);
  return Object.freeze(home);
}

/** Where the service answers on this machine. `Home.service_address` in `paths.py` says why. */
export function serviceAddress(home) {
  let joined;
  try {
    joined = JSON.parse(fs.readFileSync(home.identity_file, 'utf8'))?.role === 'joined';
  } catch {
    joined = fs.existsSync(home.owner_file);
  }
  return `unix:${joined ? home.forwarded_socket : home.service_socket}`;
}
