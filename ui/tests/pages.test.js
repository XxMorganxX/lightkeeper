// The list of pages (web/pages/index.js): each can be reached by its address, and only by its own.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const WEB = fileURLToPath(new URL('../web', import.meta.url));
globalThis.window = globalThis; // The page's modules look for the desktop shell on it as they load.
const { PAGES } = await import('../web/pages/index.js');
const { activityRoute } = await import('../web/lib/addresses.js');
const HTML = fs.readFileSync(path.join(WEB, 'index.html'), 'utf8');

const opens = (hash) => PAGES.filter((page) => page.address.test(hash)).map((page) => page.name);

test('each_page_has_a_name_of_its_own_and_every_line_of_the_sidebar_leads_to_its_page', () => {
  assert.equal(new Set(PAGES.map((page) => page.name)).size, PAGES.length);
  for (const page of PAGES.filter((one) => one.nav)) {
    assert.deepEqual(opens(`#${page.name}`), [page.name]);
    assert.match(fs.readFileSync(path.join(WEB, 'lib', 'icons.js'), 'utf8'), new RegExp(`^  ${page.name}: `, 'm'), `an icon for ${page.name}`);
  }
});

test('an_address_with_a_part_opens_one_page_and_a_wrong_one_opens_none', () => {
  const pages = { '#job=jb_0123456789ab': 'job', '#terminals=jb_0123456789ab': 'terminals', '#scouts=weekly': 'scouts', '#machine=buildbox': 'machines', '#machines': 'machines', '#sources': 'sources', '#keys': 'keys', '#source=task-tracker': 'source' };
  for (const [hash, name] of Object.entries(pages)) assert.deepEqual(opens(hash), [name], hash);
  for (const hash of ['', '#', '#nothing', '#job=jb_1', '#job=jb_0123456789ab/x', '#machine=a b', '#source=<b>', '#Today']) assert.deepEqual(opens(hash), [], hash);
});

test('a_page_index_html_holds_is_on_the_list', () => {
  const screens = [...HTML.matchAll(/<div class="screen[^"]*" id="([a-z-]+)"/g)].map((match) => match[1]);
  assert.ok(screens.length > 10);
  for (const id of screens) assert.ok(PAGES.some((page) => (page.screen || page.name) === id), id);
});

test('what_is_in_lib_never_reaches_for_the_pages_state', () => {
  const files = fs.readdirSync(path.join(WEB, 'lib'), { recursive: true }).filter((file) => String(file).endsWith('.js'));
  for (const file of files) assert.doesNotMatch(fs.readFileSync(path.join(WEB, 'lib', file), 'utf8'), /from '(\.\.\/)+(core|work|pages)\//, String(file));
});

test('the_sidebar_names_each_page_once_and_what_you_set_up_stands_in_its_own_lists', () => {
  const group = (name) => PAGES.filter((page) => page.nav?.group === name).map((page) => page.name);
  assert.deepEqual(group('move').filter((name) => name !== 'merges'), ['today', 'attention', 'lake']);
  assert.deepEqual(group('background'), ['activity', 'learnings', 'trash']);
  for (const page of PAGES.filter((one) => one.nav)) assert.ok(['move', 'background'].includes(page.nav.group), page.name);
  // Scouts has its line among the sources (scouts_light.js), always. The other three are in the page itself.
  const html = fs.readFileSync(path.join(WEB, 'index.html'), 'utf8');
  const side = html.slice(html.indexOf('id="nav"'), html.indexOf('id="harbour"'));
  // Sources and Machines have a second one beside the heading, shown only when a short window leaves rows out.
  for (const [name, links] of [['sources', 2], ['machines', 2], ['keys', 1]]) assert.equal(side.split(`href="#${name}"`).length - 1, links, name);
  assert.equal(side.match(/class="side-rest" href="#(sources|machines)" hidden/g).length, 2);
});

test('the_address_of_a_page_that_is_gone_opens_what_replaced_it', () => {
  for (const hash of ['#overview', '#jobs', '#log', '#work', '#scouts=runs', '#activity=octo%2Fdemo?run=sr_0123456789ab']) assert.deepEqual(opens(hash), ['activity'], hash);
  assert.deepEqual(opens('#research'), ['scouts']);
  assert.deepEqual(opens('#scouts?project=octo%2Fdemo'), ['scouts']);
  assert.deepEqual(opens('#task=task-tracker%3AITEM-1'), ['today']);
  assert.deepEqual(activityRoute('#jobs'), { days: 'all' });
  assert.deepEqual(activityRoute('#scouts=runs?project=octo%2Fdemo'), { only: 'scouts', project: 'octo/demo' });
  assert.deepEqual(activityRoute('#activity=%E0%A4%A'), { project: null, run: null });
});

test('a_run_an_address_names_is_opened_once_the_jobs_are_read', async () => {
  // A reload, or a link in a new window: the address is read before the first answer of the service.
  const { parts, state } = await import('../web/core/state.js');
  const page = PAGES.find((one) => one.name === 'terminals');
  const asked = [];
  globalThis.document = { getElementById: () => ({}) };
  parts.terminals = { sync() {}, count: () => 0, showMap: () => asked.push('map'), show: (id) => asked.push(id) };
  Object.assign(state, { screen: 'terminals', boardLoaded: false });
  page.shown('jb_0123456789ab');
  page.draw();
  assert.deepEqual(asked, []);
  state.boardLoaded = true;
  page.draw();
  page.draw();
  assert.deepEqual(asked, ['jb_0123456789ab']);
  page.shown(null);
  assert.deepEqual(asked.slice(1), ['map']);
});

test('flow_and_terminals_stand_under_activity_and_keep_their_addresses', () => {
  const under = PAGES.filter((page) => page.under === 'activity');
  assert.deepEqual(under.map((page) => page.name), ['flow', 'terminals']);
  for (const page of under) {
    assert.equal(page.nav, undefined, page.name);
    assert.ok(page.title, page.name); // The way back from a job's page says it.
    assert.deepEqual(opens(`#${page.name}`), [page.name]);
  }
});
