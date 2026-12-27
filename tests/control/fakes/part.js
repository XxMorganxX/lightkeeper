// Stands in for the page and for the two passes beside it: notes that it started, answers `POST /entry`.
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');

const home = process.env.LIGHTKEEPER_HOME;
const name = path.basename(__filename, '.js');
fs.appendFileSync(path.join(home, `${name}.jsonl`), `${JSON.stringify({ pid: process.pid, code: __filename, environment: process.env })}\n`);
process.on('SIGTERM', () => process.exit(0));
if (name === 'serve') {
  const socket = path.join(home, 'state/page/page.sock');
  fs.rmSync(socket, { force: true });
  http.createServer((request, response) => {
    response.writeHead(request.method === 'POST' && request.url === '/entry' ? 200 : 404);
    response.end(JSON.stringify({ url: 'http://127.0.0.1:1/enter?key=once' }));
  }).listen(socket);
} else {
  setInterval(() => {}, 1000);
}
