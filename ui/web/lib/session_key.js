// The session key the page sends as a header on every /api call (see server/session_cookie.js).
// It arrives in the entry link's fragment (`#s=<key>` or `#s=<key>&job=<id>`), which no browser
// sends to any server, and is kept in this tab's sessionStorage, which other ports' pages
// cannot read (storage is separate per origin, port included).
const KEY_PATTERN = /^[0-9a-f]{64}$/;
const JOB_ID_PATTERN = /^jb_[0-9a-f]{12}$/;
const STORAGE_NAME = 'lightkeeper.session_key';

export function readEntryFragment(hash) {
  const params = new URLSearchParams(typeof hash === 'string' ? hash.replace(/^#/, '') : '');
  const key = params.get('s');
  const jobId = params.get('job');
  return { key: key && KEY_PATTERN.test(key) ? key : null, jobId: jobId && JOB_ID_PATTERN.test(jobId) ? jobId : null };
}

/** The fragment to leave in the address bar once the key has been taken out of it. */
export function fragmentWithoutKey({ jobId }) {
  return jobId ? `#job=${jobId}` : '';
}

export function storeSessionKey(storage, key) {
  try {
    storage.setItem(STORAGE_NAME, key);
  } catch {
    // Storage may be unavailable; the key then lives only for this page load.
  }
}

export function loadSessionKey(storage) {
  try {
    const key = storage.getItem(STORAGE_NAME);
    return key && KEY_PATTERN.test(key) ? key : null;
  } catch {
    return null;
  }
}
