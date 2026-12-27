// Stable slot order for prompt, validation, graphics and accessible details.
// Endpoints are indices into the parts array. Geometry stays in the renderer.
export const models = {
  guardrail: {
    use: 'A new check protects an existing tool or process. Show the original system path, distinct from the added check.',
    slots: ['source system', 'tool at risk', 'unchanged output', 'new check(s)'],
    links: [[0, 1], [1, 2], [3, 1]],
  },
  bounds: {
    use: 'Compatibility or version testing. One current locked point versus two proposed test endpoints. Never imply all intermediate versions are tested.',
    slots: ['locked version(s)', 'lowest allowed', 'highest allowed'],
    links: [[1, 2]],
  },
  compare: {
    use: 'Failure and repair, changed behavior, performance, UX, or capability. Two rows compare causes with consequences.',
    slots: ['current behavior', 'current consequence', 'proposed change', 'expected benefit'],
    links: [[0, 1], [2, 3]],
  },
  topology: {
    use: 'Architecture, refactoring, infrastructure, or shared component changes affecting two identified consumers.',
    slots: ['upstream', 'modified component', 'consumer A', 'consumer B'],
    links: [[0, 1], [1, 2], [1, 3]],
  },
  boundary: {
    use: 'Security, isolation, or ownership. Show a changed boundary between a caller and a protected resource.',
    slots: ['caller', 'changed control', 'protected resource'],
    links: [[0, 1], [1, 2]],
  },
  coverage: {
    use: 'Test coverage or capability gap. Compare what is retained with what is newly covered.',
    slots: ['existing coverage', 'gap today', 'new coverage'],
    links: [[1, 2]],
  },
  lineage: {
    use: 'Data lineage, service handoff, or agent responsibilities. Show what changes between the producer and the consumer.',
    slots: ['producer', 'changed handoff', 'consumer'],
    links: [[0, 1], [1, 2]],
  },
  unknown: {
    use: 'Insufficient evidence for a reliable diagram. State what is known and what is missing.',
    slots: ['known scope', 'missing evidence'],
    links: [],
  },
};

export const relationships = {
  independent: 'Independent runs', sequence: 'Dependent runs', shared: 'Shared change',
  cause: 'Common cause', single: 'One run', uncertain: 'Relationship unclear',
};
