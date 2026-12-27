// This tab's session key, from the entry link.
import { setSessionKey } from '../lib/api.js';
import { fragmentWithoutKey, loadSessionKey, readEntryFragment, storeSessionKey } from '../lib/session_key.js';

function tabStorage() {
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}

/** Take the session key out of the entry link's fragment (or this tab's storage). */
export function takeSessionKey() {
  const entry = readEntryFragment(location.hash);
  if (entry.key) {
    storeSessionKey(tabStorage(), entry.key);
    // Out of the address bar and the history entry; the job to open stays.
    history.replaceState(null, '', `${location.pathname}${location.search}${fragmentWithoutKey(entry)}`);
  }
  setSessionKey(entry.key || loadSessionKey(tabStorage()));
}
