// Host and Origin checks for the UI's local server (SPEC, Isolation, and the proof; The page).
// The Host check stops DNS rebinding: a page on another site that resolves its name to
// 127.0.0.1 still sends its own name as Host. The Origin check stops another site's page
// from making the browser send a state-changing request with the session cookie.

const STATE_CHANGING_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);

function ownHosts(port) {
  return [`127.0.0.1:${port}`, `localhost:${port}`];
}

export function isAllowedHost(hostHeader, port) {
  return typeof hostHeader === 'string' && ownHosts(port).includes(hostHeader.toLowerCase());
}

export function isStateChanging(method) {
  return STATE_CHANGING_METHODS.has(method);
}

// Browsers send Origin on every state-changing request, same-origin included, so a missing
// Origin is never the page: it is refused rather than given the benefit of the doubt.
export function isAllowedOrigin(method, originHeader, port) {
  if (!isStateChanging(method)) return true;
  return ownHosts(port).map((h) => `http://${h}`).includes(originHeader);
}
