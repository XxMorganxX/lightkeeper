// The prompt, validator and renderer share the same edge order.
export const routes = {
  fork: [['origin', 'action'], ['action', 'first'], ['action', 'second'], ['first', 'result'], ['second', 'result']],
  range: [['origin', 'action'], ['action', 'first'], ['action', 'second'], ['first', 'second'], ['interval', 'result']],
  chain: [['origin', 'action'], ['action', 'first'], ['first', 'second'], ['second', 'result']],
};

export function connections(scene) {
  return routes[scene.layout].map(([from, to], index) => {
    const interval = scene.layout === 'range' && from === 'first';
    const start = from === 'interval' ? 'Both limits' : scene[from].label;
    const end = scene[to].label;
    const title = start + (interval ? ' ↔ ' : ' → ') + end;
    // Older reports have no authored explanations.
    const fallback = interval ? 'These are the lower and upper limits proposed for testing.'
      : to === 'result' ? scene.impact
      : to === 'action' ? scene.before
      : 'The proposed route connects “' + start + '” to “' + end + '”.';
    return { from, to, title, note: scene.edges?.[index] || fallback };
  });
}
