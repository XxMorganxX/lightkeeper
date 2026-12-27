// Which scene is up and which birds live there. No drawing here.

export const SCENE_ORDER = ['headland', 'storm', 'harbour'];

export const BIRDS = {
  day: { usual: ['snowball', 'fledgling', 'snowdown'], rare: 'rosy' },
  night: { usual: ['tufted', 'moonplume', 'puffling'], rare: 'crystal' },
};

/** Scenes take turns on the clock, so every window shows the same one. */
export function sceneAt(milliseconds, sceneMinutes) {
  return SCENE_ORDER[Math.floor(milliseconds / (sceneMinutes * 60000)) % SCENE_ORDER.length];
}

/**
 * The next bird to fly in: a usual one that is not here already or, very seldom, the rare one,
 * which is never here twice.
 */
export function nextBird(look, present, rareChance, random = Math.random) {
  const { usual, rare } = BIRDS[look];
  if (!present.includes(rare) && random() < rareChance) return rare;
  const away = usual.filter((bird) => !present.includes(bird));
  const choice = away.length ? away : usual;
  return choice[Math.floor(random() * choice.length)];
}
