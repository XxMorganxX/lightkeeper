// Redacts the event stream on its way to the page, the same backstop the buffered responses
// get (server.js redactKeys). Text is passed on one complete line at a time: a key never
// spans a line, so it can never be split between two writes, and each finished SSE message
// (which ends in a blank line) goes out as soon as it arrives.
import { Transform } from 'node:stream';
import { StringDecoder } from 'node:string_decoder';

export function createLineRedactor(redactText) {
  const decoder = new StringDecoder('utf8');
  let pending = '';
  return new Transform({
    transform(chunk, _encoding, callback) {
      pending += decoder.write(chunk);
      const cut = pending.lastIndexOf('\n');
      if (cut === -1) return callback();
      const complete = pending.slice(0, cut + 1);
      pending = pending.slice(cut + 1);
      return callback(null, Buffer.from(redactText(complete), 'utf8'));
    },
    flush(callback) {
      const rest = pending + decoder.end();
      pending = '';
      callback(null, rest ? Buffer.from(redactText(rest), 'utf8') : undefined);
    },
  });
}
