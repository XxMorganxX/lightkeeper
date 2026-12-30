// How the sidebar gives way in a short window, so that it never scrolls and the shore keeps its place:
// closer rows first, then shorter lists of sources and machines, with a link to the rest.

/**
 * What is tried, in order, until it fits. `fit` is how close the rows stand (data-fit, dashboard.css). `floor`
 * is how many rows, besides its pinned ones, each list must still show while it is shortened, or null where no list is shortened.
 */
export const sideLevels = () => [
  { fit: '', floor: null },
  { fit: 'tight', floor: null },
  { fit: 'tightest', floor: null },
  { fit: 'tightest', floor: 1 },
  { fit: 'tightest', floor: 0 },
];

/**
 * Which rows stay when `drop` of them have to go. A list is its rows as they stand, each '' , 'trouble' or
 * 'pin'. Plain rows go before rows in trouble, pinned ones never, each time from the end of the list that
 * shows the most. Answers one array of booleans per list.
 */
export function rowsKept(lists, drop, floor = 0) {
  const kept = lists.map((rows) => rows.map(() => true));
  const shown = (i) => kept[i].filter((stays, at) => stays && lists[i][at] !== 'pin').length;
  for (const goes of ['', 'trouble']) {
    while (drop > 0) {
      let from = -1;
      lists.forEach((rows, i) => {
        if (shown(i) <= floor || !rows.some((row, at) => row === goes && kept[i][at])) return;
        if (from < 0 || shown(i) > shown(from)) from = i;
      });
      if (from < 0) break;
      kept[from][lists[from].findLastIndex((row, at) => row === goes && kept[from][at])] = false;
      drop -= 1;
    }
  }
  return kept;
}

/**
 * The link to a list's page, or null when the whole list shows. `trouble` puts a red lamp on it, and `label`
 * says in words what the lamp says.
 */
export function restOf(rows, kept) {
  const gone = rows.filter((row, at) => !kept[at]);
  if (!gone.length) return null;
  const trouble = gone.filter((row) => row === 'trouble').length;
  const words = `${gone.length} more`;
  return { words, trouble: trouble > 0, label: trouble ? `${words}, ${trouble} in trouble` : words };
}
