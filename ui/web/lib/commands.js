// The commands a person copies from a page. Each is written once, in config.json (`commands`): the page cannot
// run any of them.
const PLAIN = /^[A-Za-z0-9_@%+:,./~][A-Za-z0-9_@%+=:,./~-]*$/;

/** A value as one word of a shell command. */
export const shellWord = (value) => (PLAIN.test(value) ? value : `'${String(value).replaceAll("'", "'\\''")}'`);

/** `command(name, values)`: the command with its `{places}` filled in. `always` holds pieces that are commands already. */
export function createCommands(texts = {}, always = {}) {
  return (name, values = {}) => {
    if (!texts[name]) throw new Error(`no command named ${name}`);
    return texts[name].replace(/\{([a-z_]+)\}/g, (_, key) => always[key] ?? shellWord(String(values[key] ?? '')));
  };
}
