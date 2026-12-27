// A person's own settings, for the page and what runs beside it. The same file, checks and words as the
// Python here, which says why each rule is what it is; `cases.json` holds both to it.
//
// Two things are Python's alone. Limits on agents are never laid on here (the parts `worker`,
// `isolation` and `service` are refused), and a name that is twice in the file goes unseen, because
// JSON.parse keeps the last one: `lightkeeper check` tells.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { findHome, realPath, wholePath } from '../common/home.js';

export const SETTINGS_VARIABLE = 'LIGHTKEEPER_SETTINGS';
const PARTS = ['ui', 'triage', 'research'];

const SCHEMA = readOwn('schema.json');
const MESSAGES = readOwn('messages.json');
const FILE = SCHEMA.file;
const COMMENT = '//';
const ANY_NAME = '*';
const BAD = Symbol('bad');
const BRANCH = Symbol('branch');

const LOOKS_LIKE_A_KEY = new RegExp(SCHEMA.looks_like_a_key.map((pattern) => `(?:${pattern})`).join('|'), 'u');
const UNSEEN = /[\x00-\x1f\x7f-\x9f\u200b\u200e\u200f\u2028\u2029\u202a-\u202e\u2066-\u2069\ufeff]|\p{Surrogate}/gu;

function readOwn(name) {
  return JSON.parse(fs.readFileSync(new URL(name, import.meta.url), 'utf8'));
}

/** The settings cannot be used. `problems` holds everything that is wrong, not just the first. */
export class SettingsError extends Error {
  constructor(problems) {
    super(problems.join('\n'));
    this.problems = problems;
  }
}

// ---------------------------------------------------------------- words

function fill(text, values) {
  return text.replace(/\{([a-z_]+)\}/g, (all, name) => (Object.hasOwn(values, name) ? String(values[name]) : all));
}

function message(which, values = {}) {
  return fill(MESSAGES[which], { file: FILE, ...values });
}

function shown(value) {
  const text = typeof value === 'string' ? value : JSON.stringify(value);
  if (LOOKS_LIKE_A_KEY.test(text)) return '(hidden)';
  const letters = [...text.replace(UNSEEN, '?')];
  const most = SCHEMA.limits.shown_chars;
  return letters.length <= most ? letters.join('') : `${letters.slice(0, most).join('')}...`;
}

function where(steps) {
  let text = '';
  for (const step of steps) {
    if (typeof step === 'number') text += `, item ${step + 1}`;
    else if (text.includes(', item ')) text += `, ${shown(step)}`;
    else text += (text ? '.' : '') + shown(step);
  }
  return text;
}

function mustBe(spec) {
  const words = MESSAGES.types;
  let text;
  if (Object.hasOwn(SCHEMA.types, spec.type)) text = SCHEMA.types[spec.type].must;
  else if (spec.type === 'one_of') text = fill(words.one_of, { options: spec.options.join(', ') });
  else if (spec.type === 'text') text = fill(words.text_or_file, spec);
  else if (spec.type === 'list' && spec.min_items) text = fill(words.list_not_empty, spec);
  else text = fill(words[spec.type], spec);
  return spec.null ? fill(MESSAGES.or_null, { must: text }) : text;
}

function distance(one, two) {
  if (Math.abs(one.length - two.length) > 2) return 3;
  const row = Array.from({ length: two.length + 1 }, (_, j) => j);
  for (let i = 1; i <= one.length; i += 1) {
    let previous = row[0];
    row[0] = i;
    for (let j = 1; j <= two.length; j += 1) {
      const above = row[j];
      row[j] = Math.min(row[j] + 1, row[j - 1] + 1, previous + (one[i - 1] === two[j - 1] ? 0 : 1));
      previous = above;
    }
  }
  return row[two.length];
}

function nearest(name, known) {
  const letters = [...name.toLowerCase()];
  let best = null;
  let least = Infinity;
  for (const candidate of known) {
    const far = distance(letters, [...candidate]);
    if (far < least) [best, least] = [candidate, far];
  }
  return least <= Math.min(2, Math.floor([...name].length / 2)) ? best : null;
}

// ---------------------------------------------------------------- the shape of the file

// An object made by hand has no prototype, so a name such as `__proto__` in the file is only a name.
const plain = () => Object.create(null);

function buildTree() {
  const root = { [BRANCH]: plain() };
  for (const key of Object.keys(SCHEMA.keys)) {
    const steps = key.split('.');
    let at = root;
    for (const step of steps.slice(0, -1)) at = at[BRANCH][step] ??= { [BRANCH]: plain() };
    at[BRANCH][steps.at(-1)] = key;
  }
  return root;
}

const TREE = buildTree();

/** Every [key in the schema, path in the file, value] that is set in checked values. */
function* entries(values, branch = TREE, at = []) {
  for (const [name, value] of Object.entries(values)) {
    const below = branch[BRANCH][name] ?? branch[BRANCH][ANY_NAME];
    if (typeof below === 'string') yield [below, [...at, name], value];
    else if (below) yield* entries(value, below, [...at, name]);
  }
}

const isObject = (value) => value !== null && typeof value === 'object' && !Array.isArray(value);

function matches(value, rule) {
  return typeof value === 'string' && [...value].length <= rule.max && new RegExp(`^(?:${rule.pattern})$`, 'u').test(value);
}

function overlaps(one, two) {
  const [a, b] = [one, two].map((text) => `${text.replace(/\/+$/, '')}/`);
  return a.startsWith(b) || b.startsWith(a);
}

class Checker {
  constructor(readText) {
    this.problems = [];
    this.readText = readText;
  }

  say(which, at, values = {}) {
    this.problems.push(message(which, { where: where(at), ...values }));
    return BAD;
  }

  file(raw) {
    if (!isObject(raw)) {
      this.problems.push(message('must_be', { where: 'the whole file', must: MESSAGES.types.section }));
      return {};
    }
    this.lookForKeys(raw, []);
    const { version = SCHEMA.version, [COMMENT]: _, ...rest } = raw;
    if (version !== SCHEMA.version) {
      this.problems.push(message('version', { version: shown(version), known: SCHEMA.version }));
      return {};
    }
    const values = this.branch(rest, TREE, []);
    this.together(values);
    return values;
  }

  lookForKeys(value, at) {
    if (Array.isArray(value)) value.forEach((item, number) => this.lookForKeys(item, [...at, number]));
    else if (isObject(value)) {
      for (const [name, below] of Object.entries(value)) {
        if (this.isFine(name, [...at, name])) this.lookForKeys(below, [...at, name]);
      }
    } else if (typeof value === 'string') this.isFine(value, at);
  }

  isFine(text, at) {
    if (LOOKS_LIKE_A_KEY.test(text)) this.say('looks_like_a_key', at);
    else if (/\p{Surrogate}/u.test(text)) this.say('broken_character', at);
    else return true;
    return false;
  }

  branch(value, branch, at) {
    const found = plain();
    if (!isObject(value)) {
      this.say('must_be', at, { must: MESSAGES.types.section });
      return found;
    }
    const under = branch[BRANCH];
    const names = under[ANY_NAME] ? SCHEMA.names[at.at(-1)] : null;
    for (const [name, below] of this.entriesOf(value, names, at)) {
      const here = [...at, name];
      const place = names ? under[ANY_NAME] : under[name];
      if (place === undefined) this.unknown(name, Object.keys(under), here);
      else if (typeof place !== 'string') found[name] = this.branch(below, place, here);
      else {
        const refused = SCHEMA.refused_values[place] ?? {};
        if (typeof below === 'string' && Object.hasOwn(refused, below)) this.say(refused[below], here);
        else {
          const checked = this.value(below, SCHEMA.keys[place], here);
          if (checked !== BAD) found[name] = checked;
        }
      }
    }
    return found;
  }

  entriesOf(value, names, at) {
    const listed = Object.entries(value).filter(([name]) => name !== COMMENT);
    if (!names) return listed;
    const rule = SCHEMA.types[names];
    const seen = new Set();
    return listed.filter(([name]) => {
      if (!matches(name, rule)) {
        this.say('bad_name', at, { name: shown(name), must: rule.must });
        return false;
      }
      const same = rule.any_case ? name.toLowerCase() : name;
      if (seen.has(same)) {
        this.say('same_name', [...at, name]);
        return false;
      }
      seen.add(same);
      return true;
    });
  }

  unknown(name, known, at) {
    const dotted = at.join('.');
    if (Object.hasOwn(SCHEMA.refused, dotted)) {
      this.say(SCHEMA.refused[dotted], at);
      return;
    }
    const near = nearest(name, known);
    if (near) this.say('unknown_near', at, { near: where([...at.slice(0, -1), near]) });
    else this.say('unknown', at, { known: known.join(', ') });
  }

  value(value, spec, at) {
    if (value === null && spec.null) return null;
    let fine;
    switch (spec.type) {
      case 'text': return this.text(value, spec, at);
      case 'list': return this.list(value, spec, at);
      case 'map': return this.map(value, spec, at);
      case 'object': return this.object(value, spec, at);
      case 'whole':
      case 'number':
        fine = Number.isFinite(value) && value >= spec.min && value <= spec.max && (spec.type === 'number' || Number.isInteger(value));
        break;
      case 'yes_no': fine = typeof value === 'boolean'; break;
      case 'one_of': fine = typeof value === 'string' && spec.options.includes(value); break;
      default: fine = matches(value, { ...SCHEMA.types[spec.type], ...(spec.max ? { max: spec.max } : {}) });
    }
    return fine ? value : this.say('must_be', at, { must: mustBe(spec) });
  }

  text(given, spec, at) {
    let value = given;
    if (isObject(value) && Object.keys(value).filter((name) => name !== COMMENT).join() === 'file') {
      value = this.fromFile(value.file, at);
      if (value === BAD) return BAD;
    }
    if (typeof value === 'string') {
      value = value.replaceAll('\r\n', '\n').replace(/^\n+|\n+$/g, '');
      if (matches(value, { pattern: SCHEMA.text, max: spec.max })) return value;
    }
    return this.say('must_be', at, { must: mustBe(spec) });
  }

  fromFile(name, at) {
    if (!matches(name, SCHEMA.text_file)) return this.say('file_name', at);
    if (!this.readText) return this.say('file_elsewhere', at);
    const { text, problem } = this.readText(name, at);
    if (problem) {
      this.problems.push(problem);
      return BAD;
    }
    return this.isFine(text, at) ? text : BAD;
  }

  list(value, spec, at) {
    if (!Array.isArray(value) || value.length < (spec.min_items ?? 0) || value.length > spec.max_items) {
      return this.say('must_be', at, { must: mustBe(spec) });
    }
    const items = value.map((item, number) => this.value(item, spec.items, [...at, number]));
    if (items.includes(BAD)) return BAD;
    if (spec.alone && items.includes(spec.alone) && items.length > 1) return this.say('stands_alone', at, { value: spec.alone });
    return items;
  }

  map(value, spec, at) {
    if (!isObject(value) || Object.keys(value).length > spec.max_items) return this.say('must_be', at, { must: mustBe(spec) });
    const before = this.problems.length;
    const found = plain();
    for (const [name, below] of this.entriesOf(value, spec.names, at)) found[name] = this.value(below, spec.values, [...at, name]);
    return this.problems.length === before ? found : BAD;
  }

  object(value, spec, at) {
    if (!isObject(value)) return this.say('must_be', at, { must: mustBe(spec) });
    const before = this.problems.length;
    const found = plain();
    for (const [name, below] of this.entriesOf(value, null, at)) {
      if (Object.hasOwn(spec.fields, name)) found[name] = this.value(below, spec.fields[name], [...at, name]);
      else this.unknown(name, Object.keys(spec.fields), [...at, name]);
    }
    for (const [name, field] of Object.entries(spec.fields)) {
      if (name in found) continue;
      if (field.required) this.say('missing', [...at, name], { must: mustBe(field) });
      else if ('default' in field) found[name] = structuredClone(field.default);
    }
    return this.problems.length === before ? found : BAD;
  }

  together(values) {
    for (const [name, project] of Object.entries(values.projects ?? {})) {
      if (project.fork != null && !name.includes('/')) this.say('fork_needs_repo', ['projects', name, 'fork']);
      else if (project.fork != null && project.fork.toLowerCase() === name.toLowerCase()) this.say('fork_is_itself', ['projects', name, 'fork']);
      if (project.scouts && project.scouts.level !== 'off' && !project.scouts.intentions?.length) {
        this.say('level_needs_intentions', ['projects', name, 'scouts']);
      }
    }
    for (const [name, machine] of Object.entries(values.machines ?? {})) {
      const own = machine.lightkeeper_dir ?? SCHEMA.keys['machines.*.lightkeeper_dir'].default;
      (machine.folders ?? []).forEach((folder, number) => {
        if (overlaps(folder, own)) this.say('folder_holds_lightkeeper', ['machines', name, 'folders', number], { own });
      });
    }
  }
}

/** The file's content, checked and without its comments. Throws SettingsError with all that is wrong. */
export function checkSettings(raw, readText = null) {
  const checker = new Checker(readText);
  const values = checker.file(raw);
  if (checker.problems.length) throw new SettingsError(checker.problems);
  return values;
}

// ---------------------------------------------------------------- finding and reading the folder

function find(given, environment) {
  const words = MESSAGES.named_by;
  if (given) return [realPath(path.resolve(given.replace(/^~(?=\/|$)/, os.homedir()))), words.argument];
  if (environment[SETTINGS_VARIABLE]) return named(environment[SETTINGS_VARIABLE], words.environment);
  const home = findHome(environment);
  let written = '';
  try {
    written = fs.readFileSync(home.settings_folder_file, 'utf8').replace(/\n+$/, '');
  } catch (error) {
    if (error.code === 'ENOENT') return [realPath(home.settings), null];
  }
  return named(written, fill(words.remembered, { path: home.settings_folder_file }));
}

function named(text, namedBy) {
  let whole;
  try {
    whole = wholePath(text, namedBy);
  } catch {
    throw new SettingsError([message('folder_not_whole', { named_by: namedBy })]);
  }
  return [realPath(whole), namedBy];
}

/** The folder given, else LIGHTKEEPER_SETTINGS, else the one state/settings-folder names, else `settings/`. */
export function findFolder(given = null, environment = process.env) {
  return find(given, environment)[0];
}

/** Reads and checks the whole file. No folder named and no file there: empty settings, the normal first run. */
export function loadSettings(given = null, environment = process.env) {
  const [folder, namedBy] = find(given, environment);
  if (!isFolder(folder)) {
    if (namedBy === null && !exists(folder)) return new Settings({}, folder);
    throw new SettingsError([message('folder_missing', { folder, named_by: namedBy ?? folder })]);
  }
  if (!exists(path.join(folder, FILE))) {
    if (namedBy === null) return new Settings({}, folder);
    throw new SettingsError([message('folder_empty', { folder, named_by: namedBy })]);
  }
  return new Settings(checkSettings(parse(readSettingsFile(folder)), (name, at) => readText(folder, name, at)), folder);
}

function exists(file) {
  return fs.lstatSync(file, { throwIfNoEntry: false }) !== undefined;
}

function isFolder(folder) {
  return fs.statSync(folder, { throwIfNoEntry: false })?.isDirectory() ?? false;
}

class Refused extends Error {
  constructor(reason, said = null) {
    super(reason);
    this.reason = reason;
    this.said = said;
  }
}

function checkOwner(file, found) {
  if (found.uid !== process.geteuid() && found.uid !== 0) throw new Refused('owner', message('not_yours', { path: file }));
  if (found.mode & 0o002) throw new Refused('owner', message('others_can_change', { path: file }));
}

function readInside(folder, name, most) {
  const file = path.join(folder, name);
  if (!exists(file)) throw new Refused('missing');
  let descriptor = null;
  try {
    const real = realPath(file);
    if (!real.startsWith(`${folder.replace(/\/+$/, '')}/`)) throw new Refused('link');
    let inside = folder;
    checkOwner(inside, fs.statSync(inside));
    for (const step of path.relative(folder, path.dirname(real)).split('/').filter(Boolean)) {
      inside = path.join(inside, step);
      checkOwner(inside, fs.statSync(inside));
    }
    const { O_RDONLY, O_NOFOLLOW, O_NONBLOCK } = fs.constants;
    descriptor = fs.openSync(real, O_RDONLY | O_NOFOLLOW | O_NONBLOCK);
    const found = fs.fstatSync(descriptor);
    if (!found.isFile()) throw new Refused('not_plain');
    checkOwner(real, found);
    const content = fs.readFileSync(descriptor);
    if (content.length > most) throw new Refused('too_large');
    try {
      return new TextDecoder('utf-8', { fatal: true }).decode(content);
    } catch {
      throw new Refused('not_text');
    }
  } catch (error) {
    if (error instanceof Refused) throw error;
    throw new Refused(error.code === 'ENOENT' ? 'missing' : 'unreadable');
  } finally {
    if (descriptor !== null) fs.closeSync(descriptor);
  }
}

function readSettingsFile(folder) {
  const most = SCHEMA.limits.settings_file_bytes;
  try {
    return readInside(folder, FILE, most);
  } catch (error) {
    if (!(error instanceof Refused)) throw error;
    const reason = error.reason === 'missing' ? 'unreadable' : error.reason;
    throw new SettingsError([error.said ?? message(`settings_${reason}`, { folder, most: Math.floor(most / 1024) })]);
  }
}

function readText(folder, name, at) {
  const most = SCHEMA.limits.text_file_bytes;
  try {
    return { text: readInside(folder, name, most), problem: null };
  } catch (error) {
    if (!(error instanceof Refused)) throw error;
    const values = { where: where(at), name: shown(name), most: Math.floor(most / 1024) };
    return { text: null, problem: error.said ?? message(`file_${error.reason}`, values) };
  }
}

function parse(text) {
  try {
    return JSON.parse(text);
  } catch (error) {
    // Only some versions of Node say where, as a count of characters.
    const position = /position (\d+)/.exec(error.message);
    if (!position) throw new SettingsError([message('not_json_no_line')]);
    const line = text.slice(0, Number(position[1])).split('\n').length;
    throw new SettingsError([message('not_json', { line })]);
  }
}

/** What a person set, checked. Empty when they set nothing. */
export class Settings {
  constructor(values, folder = null) {
    this.values = values;
    this.folder = folder;
  }

  /** Which keys are set. Never a value. */
  names() {
    return [...entries(this.values)].map(([, at]) => where(at));
  }

  /** What was set, or the default. */
  get(key) {
    let value = this.values;
    for (const step of key.split('.')) value = isObject(value) && Object.hasOwn(value, step) ? value[step] : undefined;
    return structuredClone(value === undefined ? SCHEMA.keys[key].default : value);
  }

  /** What was set for one machine, without defaults. Undefined for one that has no entry, or no name. */
  machine(name) {
    const machines = this.values.machines ?? {};
    return name !== null && Object.hasOwn(machines, name) ? structuredClone(machines[name]) : undefined;
  }
}

// ---------------------------------------------------------------- laying them over a part's config

class Looser extends Error {
  constructor(which, values) {
    super(which);
    this.which = which;
    this.values = values;
  }
}

const RULES = {
  replace: (shipped, now, given, spec) => (spec.times ? given * spec.times : given),
  add(shipped, now, given, spec) {
    if (!Array.isArray(now)) {
      const joined = { ...now };
      for (const [name, more] of Object.entries(given)) joined[name] = RULES.add(null, now[name] ?? [], more, {});
      return joined;
    }
    if (!spec.same_by) return [...new Set([...now, ...given])];
    const fresh = new Map(given.map((item) => [item[spec.same_by], item]));
    const kept = now.map((item) => {
      const instead = fresh.get(item[spec.same_by]) ?? item;
      fresh.delete(item[spec.same_by]);
      return instead;
    });
    return [...kept, ...fresh.values()];
  },
  keep(shipped, now, given, spec) {
    for (const item of given) if (!shipped.includes(item)) throw new Looser('not_allowed', { value: shown(item) });
    if (spec.must_keep && !given.includes(spec.must_keep)) throw new Looser('must_keep', { value: spec.must_keep });
    return now.filter((item) => given.includes(item));
  },
  least(shipped, now, given) {
    if (given > shipped) throw new Looser('too_high', { value: given, shipped });
    return Math.min(now, given);
  },
  most(shipped, now, given) {
    if (given < shipped) throw new Looser('too_low', { value: given, shipped });
    return Math.max(now, given);
  },
  append(shipped, now, given) {
    if (!given.length) return now;
    const lines = [...SCHEMA.owners_rules_heading, '', ...(Array.isArray(given) ? given : [given])];
    return Array.isArray(now) ? [...now, '', ...lines] : `${now.replace(/\n+$/, '')}\n\n${lines.join('\n')}`;
  },
};

function place(config, target) {
  const steps = target.split('.');
  let at = config;
  for (const step of steps.slice(0, -1)) at = isObject(at) ? at[step] : undefined;
  if (!isObject(at) || !Object.hasOwn(at, steps.at(-1))) {
    // A mistake in Lightkeeper, not in the person's file: schema.json and the config drifted apart.
    throw new Error(`schema.json sends a setting to ${target}, which that part's config does not have`);
  }
  return [at, steps.at(-1)];
}

/** A copy of `config`, what `part` ships, with what the settings say about it laid over it. */
export function applySettings(part, config, settings) {
  if (!PARTS.includes(part)) throw new Error(`settings for ${part} are laid on by Python only`);
  const result = structuredClone(config);
  const problems = [];
  for (const [key, at, value] of entries(settings.values)) {
    const spec = SCHEMA.keys[key];
    if (value === null && spec.null === 'as shipped') continue;
    for (const target of (spec.to ?? []).filter((name) => name.startsWith(`${part}:`)).map((name) => name.slice(part.length + 1))) {
      const [into, last] = place(result, target);
      const [shipped] = place(config, target);
      try {
        into[last] = RULES[spec.rule ?? 'replace'](shipped[last], into[last], structuredClone(value), spec);
      } catch (error) {
        if (!(error instanceof Looser)) throw error;
        problems.push(message(error.which, { where: where(at), things: spec.things, ...error.values }));
      }
    }
  }
  if (problems.length) throw new SettingsError(problems);
  return result;
}
