// Turns a Claude Code session transcript (JSON lines) into a conversation to show.
// Kept: entries of type "user" or "assistant", and their text, tool_use and tool_result
// blocks. Skipped: meta and sidechain entries, and thinking blocks. Consecutive pieces from the
// same role are merged into one turn, and tool results join the agent turn whose calls they
// answer. Nothing kept is dropped or reordered. The output is plain data; rendering is the caller's job
// and must treat every string as untrusted text.

function flattenToolResult(content) {
  if (typeof content === 'string') return content;
  if (Array.isArray(content)) {
    return content
      .map((piece) => (piece && piece.type === 'text' && typeof piece.text === 'string' ? piece.text : ''))
      .filter((text) => text.length > 0)
      .join('\n');
  }
  return content == null ? '' : JSON.stringify(content);
}

function blocksOf(content) {
  if (typeof content === 'string') return content ? [{ type: 'text', text: content }] : [];
  if (!Array.isArray(content)) return [];
  const blocks = [];
  for (const block of content) {
    if (!block || typeof block !== 'object') continue;
    if (block.type === 'text' && typeof block.text === 'string' && block.text.length > 0) {
      blocks.push({ type: 'text', text: block.text });
    } else if (block.type === 'tool_use') {
      blocks.push({ type: 'tool_use', name: String(block.name || ''), input: block.input === undefined ? {} : block.input });
    } else if (block.type === 'tool_result') {
      blocks.push({ type: 'tool_result', content: flattenToolResult(block.content), isError: block.is_error === true });
    }
  }
  return blocks;
}

/** @returns {{turns: Array<{role: 'user'|'assistant', blocks: object[]}>, skippedLines: number}} */
export function parseTranscript(text) {
  const turns = [];
  let skippedLines = 0;
  for (const line of String(text).split(/\r?\n/)) {
    if (line.trim() === '') continue;
    let entry;
    try {
      entry = JSON.parse(line);
    } catch {
      skippedLines += 1;
      continue;
    }
    if (!entry || typeof entry !== 'object' || Array.isArray(entry)) {
      skippedLines += 1;
      continue;
    }
    if (entry.type !== 'user' && entry.type !== 'assistant') continue;
    if (entry.isMeta || entry.isSidechain) continue;
    const blocks = blocksOf(entry.message && entry.message.content);
    if (blocks.length === 0) continue;
    const last = turns[turns.length - 1];
    // The file stores tool results as "user" entries, but no person said them: they are the
    // answers to the agent's calls, so they join the agent's turn. A user entry with any words
    // of its own stays a user turn.
    const onlyToolResults = entry.type === 'user' && blocks.every((block) => block.type === 'tool_result');
    if (last && (last.role === entry.type || (onlyToolResults && last.role === 'assistant'))) last.blocks.push(...blocks);
    else turns.push({ role: entry.type, blocks });
  }
  return { turns, skippedLines };
}
