// Minimal server-sent events parser for the Electron side, which follows the event stream
// through Node rather than a browser EventSource. Handles what the service sends: `id:`,
// `data:` and comment lines (SPEC, The API).

export function createSseParser(onMessage) {
  let buffer = '';
  let id = null;
  let dataLines = [];

  function dispatchLine(line) {
    if (line === '') {
      if (dataLines.length) onMessage({ id, data: dataLines.join('\n') });
      id = null;
      dataLines = [];
      return;
    }
    if (line.startsWith(':')) return;
    const colon = line.indexOf(':');
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? '' : line.slice(colon + 1);
    if (value.startsWith(' ')) value = value.slice(1);
    if (field === 'id') id = value;
    else if (field === 'data') dataLines.push(value);
  }

  return {
    push(chunk) {
      buffer += chunk;
      let newline;
      while ((newline = buffer.search(/\r?\n/)) !== -1) {
        const line = buffer.slice(0, newline);
        buffer = buffer.slice(buffer[newline] === '\r' ? newline + 2 : newline + 1);
        dispatchLine(line);
      }
    },
  };
}
