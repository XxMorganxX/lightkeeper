// The way a bird takes when it leaves the picture and flies through the page. Depth
// goes on from the scene's: the page itself lies at PAGE_DEPTH, a bird deeper than that is behind
// the cards, and one nearer than that is between them and the reader. No page here.

export const PAGE_DEPTH = 0.75;

/**
 * The way out, for a page of cards: `first()` crosses into the page and flies two figures, and
 * `more()` is another figure for a bird with strength left. Places are `[across, down, depth]` in
 * window pixels.
 */
export function wayThrough({ left, width, height, cards, isOpen }, random) {
  const between = (a, b) => a + random() * (b - a);
  const at = (across, down, z) => [left + (width - left) * across, height * down, z];

  /** Over a card's edge into the gap, down behind its corner, and out at the side to the front. */
  function behindCorner() {
    const ways = cards.flatMap((card) =>
      [-1, 1].flatMap((side) =>
        [-1, 1].map((end) => {
          const x = side < 0 ? card.left : card.right;
          const y = end < 0 ? card.top : card.bottom;
          const inX = Math.min(110, (card.right - card.left) * 0.4);
          const inY = Math.min(110, (card.bottom - card.top) * 0.6);
          return {
            over: [x - side * inX, y + end * 20],
            under: [x - side * inX * 0.35, y - end * inY * 0.4],
            beside: [x + side * 18, y - end * inY],
            front: [x - side * inX * 1.6, y - end * inY * 1.7],
          };
        }),
      ),
    );
    const open = ways.filter(({ over, beside }) => isOpen(...over) && isOpen(...beside));
    if (!open.length) return null;
    const { over, under, beside, front } = open[Math.floor(random() * open.length)];
    return [
      [...over, PAGE_DEPTH - 0.05],
      [...under, 0.3],
      [...beside, PAGE_DEPTH],
      [...front, between(1.7, 2.1)],
    ];
  }
  /** Along the top of the page, small and far away. */
  const farOff = () => [at(0.26, 0.13, 0.85), at(0.52, between(0.06, 0.1), 0.2), at(0.82, 0.12, 0.25), at(0.95, 0.36, 0.9)];
  /** Out of the page and almost onto the glass, then a hard bank away. */
  const toGlass = () => {
    const down = between(0.42, 0.6);
    return [at(0.36, down + 0.1, 0.8), at(0.54, down + 0.06, 1.8), at(0.68, down - 0.08, 2.7), at(0.86, down - 0.26, 1.4)];
  };

  const figure = () => [behindCorner, farOff, toGlass][Math.floor(random() * 3)]() || toGlass();
  return {
    first() {
      const figures = [behindCorner() || farOff(), random() < 0.5 ? farOff() : toGlass()];
      if (random() < 0.5) figures.reverse();
      return [at(0.12, between(0.5, 0.66), 1.2), ...figures.flat()];
    },
    more: () => [at(between(0.3, 0.75), between(0.35, 0.65), between(1, 1.5)), ...figure()],
  };
}
