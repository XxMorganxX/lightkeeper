import { test } from 'node:test';
import assert from 'node:assert/strict';
import { parseMarkdown, parseInline, visibleText } from '../web/lib/markdown.js';

const text = (value) => ({ t: 'text', v: value });

test('reads_headings_paragraphs_and_rules', () => {
  assert.deepEqual(parseMarkdown('# Title\n\nFirst line\nsecond line\n\n---\n\n### Deep'), [
    { type: 'heading', level: 1, inline: [text('Title')] },
    { type: 'paragraph', inline: [text('First line\nsecond line')] },
    { type: 'rule' },
    { type: 'heading', level: 3, inline: [text('Deep')] },
  ]);
});

test('a_hash_without_a_space_is_not_a_heading', () => {
  assert.deepEqual(parseMarkdown('#48 is ready'), [{ type: 'paragraph', inline: [text('#48 is ready')] }]);
});

test('reads_points_sub_points_and_sub_sub_points', () => {
  const [list] = parseMarkdown('- one\n  - one a\n    - one a i\n  - one b\n- two');
  assert.equal(list.type, 'list');
  assert.equal(list.ordered, false);
  assert.deepEqual(list.items.map((item) => item.inline[0].v), ['one', 'two']);
  const sub = list.items[0].children[0];
  assert.deepEqual(sub.items.map((item) => item.inline[0].v), ['one a', 'one b']);
  assert.equal(sub.items[0].children[0].items[0].inline[0].v, 'one a i');
  assert.deepEqual(list.items[1].children, []);
});

test('reads_numbered_lists_and_check_boxes', () => {
  const [numbered] = parseMarkdown('1. first\n2. second');
  assert.equal(numbered.ordered, true);
  assert.equal(numbered.items.length, 2);
  const [checks] = parseMarkdown('- [ ] open\n- [x] done\n- plain');
  assert.deepEqual(checks.items.map((item) => item.checked), [false, true, null]);
  assert.equal(checks.items[0].inline[0].v, 'open');
});

test('a_list_item_can_run_onto_the_next_line', () => {
  const [list] = parseMarkdown('- first line\n  carries on\n- next');
  assert.equal(list.items[0].inline[0].v, 'first line\ncarries on');
  assert.equal(list.items.length, 2);
});

test('reads_fenced_code_as_it_is_typed', () => {
  assert.deepEqual(parseMarkdown('```js\nconst a = **b**;\n  - not a list\n```\nafter'), [
    { type: 'code', text: 'const a = **b**;\n  - not a list' },
    { type: 'paragraph', inline: [text('after')] },
  ]);
  // A fence that never closes still shows its text.
  assert.deepEqual(parseMarkdown('```\nleft open'), [{ type: 'code', text: 'left open' }]);
});

test('reads_quotes_and_tables', () => {
  const [quote] = parseMarkdown('> said once\n> - with a point');
  assert.equal(quote.type, 'quote');
  assert.deepEqual(quote.blocks.map((b) => b.type), ['paragraph', 'list']);
  const [table] = parseMarkdown('| Check | Result |\n|---|---|\n| tests | `pass` |\n| lint | fail |');
  assert.equal(table.type, 'table');
  assert.deepEqual(table.head, [[text('Check')], [text('Result')]]);
  assert.deepEqual(table.rows[0], [[text('tests')], [{ t: 'code', v: 'pass' }]]);
  assert.equal(table.rows.length, 2);
});

test('reads_bold_italic_and_code_inside_a_line', () => {
  assert.deepEqual(parseInline('a **bold** and *slanted* and `code **kept**`'), [
    text('a '), { t: 'strong', c: [text('bold')] }, text(' and '), { t: 'em', c: [text('slanted')] }, text(' and '), { t: 'code', v: 'code **kept**' },
  ]);
  assert.deepEqual(parseInline('snake_case_name and 2 * 3 * 4'), [text('snake_case_name and 2 * 3 * 4')]);
  assert.deepEqual(parseInline('**never closed'), [text('**never closed')]);
});

test('a_link_keeps_its_address_in_sight', () => {
  assert.deepEqual(parseInline('see [the docs](https://example.com/a) now'), [
    text('see '), { t: 'link', c: [text('the docs')], url: 'https://example.com/a' }, text(' now'),
  ]);
});

test('nothing_but_the_marks_is_dropped', () => {
  const source = '<script>alert(1)</script> <!-- hidden --> &amp; [x](javascript:alert(1))';
  const seen = visibleText(parseMarkdown(source));
  for (const part of ['<script>alert(1)</script>', '<!-- hidden -->', '&amp;', 'javascript:alert(1)']) assert.ok(seen.includes(part), part);
});

test('every_line_of_a_long_mixed_text_is_still_there', () => {
  const lines = ['# Heading', 'para one', '', '- point', '  - sub point', '    1. numbered', '> quoted', '', '| a | b |', '|---|---|', '| c | d |', '```', 'code line', '```', 'tail'];
  const seen = visibleText(parseMarkdown(lines.join('\n')));
  for (const word of ['Heading', 'para one', 'point', 'sub point', 'numbered', 'quoted', 'a', 'b', 'c', 'd', 'code line', 'tail']) assert.ok(seen.includes(word), word);
});

test('odd_input_does_not_throw_and_depth_is_capped', () => {
  for (const value of [null, undefined, 42, '', '\n\n\n', '- ', '|', '>', '#', '```']) assert.ok(Array.isArray(parseMarkdown(value)));
  const deep = Array.from({ length: 40 }, (_, i) => `${'  '.repeat(i)}- level ${i}`).join('\n');
  const seen = visibleText(parseMarkdown(deep));
  assert.ok(seen.includes('level 0') && seen.includes('level 39'));
  let depth = 0;
  for (let node = parseMarkdown(deep)[0]; node && node.type === 'list'; node = node.items[0].children.find((child) => child.type === 'list')) depth += 1;
  assert.ok(depth <= 8, `depth ${depth}`);
});
