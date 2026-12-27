// The page as `lightkeeper up` runs it (lightkeeper/control/page_tool.py): with your settings, and a door
// for `lightkeeper open`.
//
// The door is `POST /entry` on a Unix socket in the state folder, which only your own account can open. It
// answers with a new one-time link. The link itself is never printed here: this output goes into a log.
//
// `npm run web` runs server.js instead, which prints one link and has no door.
import fs from 'node:fs';
import http from 'node:http';
import net from 'node:net';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

import { findHome } from '../lightkeeper/common/home.js';
import { start } from './server.js';
import { readConfigs } from './server/owner_settings.js';

/** What `start` is given: the configs with your settings in them. */
export function optionsWithSettings(environment = process.env) {
  const { ui, research } = readConfigs(environment);
  // A browser gives a cookie to every port of an address, so two installations on one machine would log each
  // other out.
  const config = { ...ui, session_cookie_name: `${ui.session_cookie_name}_${ui.ui_port}` };
  return { config, researchSettings: research };
}

/** Whether something answers on the socket. One that a killed page left behind does not. */
function answers(socket) {
  return new Promise((resolve) => {
    const probe = net.connect(socket);
    probe.on('connect', () => { probe.destroy(); resolve(true); });
    probe.on('error', () => resolve(false));
  });
}

/** Opens the door. `mintEntryUrl` makes one link. */
export async function openEntrySocket(socket, mintEntryUrl) {
  fs.mkdirSync(path.dirname(socket), { recursive: true, mode: 0o700 });
  // The folder, not the socket's own mode, is what keeps other accounts out while it is being made.
  fs.chmodSync(path.dirname(socket), 0o700);
  if (await answers(socket)) throw new Error('another page already runs here');
  fs.rmSync(socket, { force: true });
  const server = http.createServer((req, res) => {
    req.resume();
    const found = req.url === '/entry';
    const status = !found ? 404 : req.method !== 'POST' ? 405 : 200;
    const body = JSON.stringify(status === 200 ? { url: mintEntryUrl() } : { error: { code: 'not_found', message: 'Only POST /entry.' } });
    res.writeHead(status, { 'content-type': 'application/json', 'content-length': Buffer.byteLength(body), 'cache-control': 'no-store' });
    res.end(body);
  });
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(socket, resolve);
  });
  fs.chmodSync(socket, 0o600);
  return server;
}

async function main() {
  const ui = await start(optionsWithSettings());
  const door = await openEntrySocket(findHome().page_socket, () => ui.mintEntryUrl());
  process.stdout.write(`The page is at ${ui.origin}. For a link to it: lightkeeper open\n`);
  const shutdown = () => {
    door.close();
    door.closeAllConnections();
    ui.close().then(() => process.exit(0));
  };
  process.on('SIGINT', shutdown);
  process.on('SIGTERM', shutdown);
}

const isMain = process.argv[1] && import.meta.url === pathToFileURL(fs.realpathSync(process.argv[1])).href;
if (isMain) {
  main().catch((err) => {
    process.stderr.write(`The page could not start: ${err.message}\n`);
    process.exit(1);
  });
}
