// Reads Markdown into a plain tree, so text can be shown as an outline: headings, points and
// sub-points, check boxes, code, quotes and tables. lib/markdown_view.js turns the
// tree into nodes.
//
// The text is untrusted (a work order, an agent's message), and what the page shows must not
// hide what a run was given. So this reader has two rules:
//   - It drops nothing but the marks themselves. Raw HTML, comments and entities stay as typed.
//   - A link is not followed anywhere: the tree keeps its address so the view can show it.
// It is a reader for display, not a full CommonMark parser. What it does not know stays text.

// Deeper nesting than this is shown as text inside the last level.
const MAX_DEPTH = 6;
// Longer text than this is cut before reading; the caller shows the exact text when it matters.
const MAX_CHARS = 60000;

const FENCE = /^ *```/;
const HEADING = /^ {0,3}(#{1,6}) +(.*)$/;
const RULE = /^ {0,3}([-*_])(?: *\1){2,} *$/;
const QUOTE = /^ {0,3}> ?/;
const ITEM = /^( *)([-*+]|\d{1,9}[.)])(?: +(.*))?$/;
const CHECK = /^\[([ xX])\](?: +(.*))?$/;
const TABLE_RULE = /^[\s|:-]*-[\s|:-]*$/;

function isTableStart(lines, i) {
  return lines[i].includes('|') && i + 1 < lines.length && lines[i + 1].includes('|') && TABLE_RULE.test(lines[i + 1]);
}

function startsBlock(lines, i) {
  const line = lines[i];
  return FENCE.test(line) || HEADING.test(line) || RULE.test(line) || QUOTE.test(line) || ITEM.test(line) || isTableStart(lines, i);
}

function indentOf(line) {
  return line.length - line.trimStart().length;
}

function cells(line) {
  let row = line.trim();
  if (row.startsWith('|')) row = row.slice(1);
  if (row.endsWith('|')) row = row.slice(0, -1);
  return row.split('|').map((cell) => parseInline(cell.trim()));
}

/** One list, starting at `start`. Returns the list and the index of the first line after it. */
function readList(lines, start, depth) {
  const first = ITEM.exec(lines[start]);
  const base = first[1].length;
  const ordered = /\d/.test(first[2]);
  const items = [];
  let i = start;
  while (i < lines.length) {
    const marker = ITEM.exec(lines[i]);
    if (!marker || marker[1].length !== base || /\d/.test(marker[2]) !== ordered || RULE.test(lines[i])) break;
    const offset = base + marker[2].length + 1;
    const body = [marker[3] || ''];
    i += 1;
    // The item owns every following line that is indented past its marker, and blank lines
    // between such lines.
    while (i < lines.length) {
      if (lines[i].trim() === '') {
        let next = i + 1;
        while (next < lines.length && lines[next].trim() === '') next += 1;
        if (next >= lines.length || indentOf(lines[next]) <= base) break;
        body.push('');
        i += 1;
      } else if (indentOf(lines[i]) > base) {
        body.push(lines[i].slice(Math.min(indentOf(lines[i]), offset)));
        i += 1;
      } else {
        break;
      }
    }
    let checked = null;
    const check = CHECK.exec(body[0]);
    if (check) {
      checked = check[1] !== ' ';
      body[0] = check[2] || '';
    }
    // The item's own words run until the first line that starts something else.
    let own = 1;
    if (depth < MAX_DEPTH) {
      while (own < body.length && body[own].trim() !== '' && !startsBlock(body, own)) own += 1;
    } else {
      own = body.length;
    }
    items.push({
      checked,
      inline: parseInline(body.slice(0, own).map((line) => line.trim()).join('\n').trim()),
      children: parseBlocks(body.slice(own), depth + 1),
    });
    while (i < lines.length && lines[i].trim() === '' && i + 1 < lines.length && ITEM.test(lines[i + 1]) && indentOf(lines[i + 1]) === base) i += 1;
  }
  return { list: { type: 'list', ordered, items }, next: i };
}

function parseBlocks(lines, depth) {
  const blocks = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (line.trim() === '') {
      i += 1;
    } else if (FENCE.test(line)) {
      const code = [];
      i += 1;
      while (i < lines.length && !/^ *``` *$/.test(lines[i])) {
        code.push(lines[i]);
        i += 1;
      }
      i += 1;
      blocks.push({ type: 'code', text: code.join('\n') });
    } else if (HEADING.test(line)) {
      const [, marks, words] = HEADING.exec(line);
      blocks.push({ type: 'heading', level: marks.length, inline: parseInline(words.trim()) });
      i += 1;
    } else if (RULE.test(line)) {
      blocks.push({ type: 'rule' });
      i += 1;
    } else if (QUOTE.test(line) && depth < MAX_DEPTH) {
      const inner = [];
      while (i < lines.length && QUOTE.test(lines[i])) {
        inner.push(lines[i].replace(QUOTE, ''));
        i += 1;
      }
      blocks.push({ type: 'quote', blocks: parseBlocks(inner, depth + 1) });
    } else if (isTableStart(lines, i)) {
      const head = cells(line);
      const rows = [];
      i += 2;
      while (i < lines.length && lines[i].includes('|') && lines[i].trim() !== '') {
        rows.push(cells(lines[i]));
        i += 1;
      }
      blocks.push({ type: 'table', head, rows });
    } else if (ITEM.test(line)) {
      const read = readList(lines, i, depth);
      blocks.push(read.list);
      i = read.next;
    } else {
      const words = [line.trim()];
      i += 1;
      while (i < lines.length && lines[i].trim() !== '' && !startsBlock(lines, i)) {
        words.push(lines[i].trim());
        i += 1;
      }
      blocks.push({ type: 'paragraph', inline: parseInline(words.join('\n')) });
    }
  }
  return blocks;
}

const WORD = /[A-Za-z0-9]/;

/** The marks inside one line or paragraph: `code`, **bold**, *italic*, [words](address). */
export function parseInline(value) {
  const source = typeof value === 'string' ? value : '';
  const out = [];
  let plain = '';
  // A closing mark that was looked for and not found is not looked for again.
  const none = new Set();
  const flush = () => {
    if (plain) out.push({ t: 'text', v: plain });
    plain = '';
  };
  const closer = (mark, from) => {
    if (none.has(mark)) return -1;
    const at = source.indexOf(mark, from);
    if (at === -1) none.add(mark);
    return at;
  };
  let i = 0;
  while (i < source.length) {
    const ch = source[i];
    if (ch === '`') {
      const end = closer('`', i + 1);
      if (end > i + 1) {
        flush();
        out.push({ t: 'code', v: source.slice(i + 1, end) });
        i = end + 1;
        continue;
      }
    } else if (ch === '*' && source[i + 1] === '*') {
      const end = closer('**', i + 2);
      if (end > i + 2 && source[i + 2].trim() !== '') {
        flush();
        out.push({ t: 'strong', c: parseInline(source.slice(i + 2, end)) });
        i = end + 2;
        continue;
      }
    } else if (ch === '*' || ch === '_') {
      const before = i > 0 ? source[i - 1] : ' ';
      const opens = source[i + 1] !== undefined && source[i + 1].trim() !== '' && source[i + 1] !== ch && (ch === '*' || !WORD.test(before));
      let end = opens ? closer(ch, i + 2) : -1;
      // The closing mark sits right after a word, and for _ not inside one (snake_case).
      while (end !== -1 && (source[end - 1].trim() === '' || (ch === '_' && WORD.test(source[end + 1] || ' ')))) end = source.indexOf(ch, end + 1);
      if (end !== -1) {
        flush();
        out.push({ t: 'em', c: parseInline(source.slice(i + 1, end)) });
        i = end + 1;
        continue;
      }
    } else if (ch === '[') {
      const link = /^\[([^\]\n]+)\]\(([^)\s]+)\)/.exec(source.slice(i, i + 2200));
      if (link) {
        flush();
        out.push({ t: 'link', c: parseInline(link[1]), url: link[2] });
        i += link[0].length;
        continue;
      }
    }
    plain += ch;
    i += 1;
  }
  flush();
  return out;
}

/** @param {unknown} value Markdown text. Anything else reads as nothing. */
export function parseMarkdown(value) {
  if (typeof value !== 'string') return [];
  return parseBlocks(value.slice(0, MAX_CHARS).replace(/\r\n?/g, '\n').split('\n'), 0);
}

function inlineText(nodes) {
  return nodes.map((node) => {
    if (node.t === 'text' || node.t === 'code') return node.v;
    if (node.t === 'link') return `${inlineText(node.c)} (${node.url})`;
    return inlineText(node.c);
  }).join('');
}

/** Every word a reader of the formatted text sees, in order. For tests and for labels. */
export function visibleText(blocks) {
  return blocks.map((block) => {
    switch (block.type) {
      case 'heading':
      case 'paragraph':
        return inlineText(block.inline);
      case 'code':
        return block.text;
      case 'quote':
        return visibleText(block.blocks);
      case 'list':
        return block.items.map((item) => [inlineText(item.inline), visibleText(item.children)].filter(Boolean).join('\n')).join('\n');
      case 'table':
        return [block.head, ...block.rows].map((row) => row.map(inlineText).join(' ')).join('\n');
      default:
        return '';
    }
  }).filter(Boolean).join('\n');
}
