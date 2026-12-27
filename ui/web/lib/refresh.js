// Never let a slow read overwrite a newer one. A burst of events while reading needs just one more read,
// taken after the burst.
export function serializeRefresh(read) {
  let active = null;
  let trailing = null;
  return function refresh() {
    if (!active) {
      active = Promise.resolve().then(read).finally(() => { active = null; });
      return active;
    }
    function next() {
      trailing = null;
      return refresh();
    }
    return (trailing ??= active.then(next, next));
  };
}
