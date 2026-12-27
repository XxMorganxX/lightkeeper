// How wide the sidebar is, as a multiple of its usual width. No page here.

export const SIDE_MOST = 1.3;
const STEP = 0.05;
const COOKIE = 'lightkeeper_side_size';
const YEAR_SECONDS = 31536000;

/** Any number to a size that can be shown; anything else to the usual size. */
export function toSize(value) {
  const size = parseFloat(value);
  return Number.isFinite(size) ? Math.min(SIDE_MOST, Math.max(1, size)) : 1;
}

/** The size after a key on the handle, or null when the key means nothing to it. */
export function sizeAfterKey(size, key) {
  const sizes = { Home: 1, End: SIDE_MOST, ArrowRight: size + STEP, ArrowLeft: size - STEP };
  return key in sizes ? toSize(sizes[key]) : null;
}

// A cookie and not local storage: the app serves the page from a new port at each launch, and only
// cookies outlive that.
export function readSize(cookies) {
  const found = String(cookies)
    .split(';')
    .map((part) => part.trim())
    .find((part) => part.startsWith(`${COOKIE}=`));
  return toSize(found?.slice(COOKIE.length + 1));
}

export function sizeCookie(size) {
  return `${COOKIE}=${toSize(size).toFixed(3)}; Path=/; SameSite=Strict; Max-Age=${YEAR_SECONDS}`;
}
