// Turns a session transcript, as it arrives in pieces, into the lines a terminal tab shows: the work order, the
// agent's words, each command, each file tool with its path,
// and what came back. Same reading as lib/transcript.js: meta and sidechain entries and
// thinking are skipped; nothing shown is reordered. The output is plain data and every string
// in it is untrusted text.

const FILE_TOOLS = new Set(['Read', 'Edit', 'Write', 'Glob', 'Grep', 'NotebookEdit']);

function flatten(content) {
  if (typeof content === 'string') return content;
  if (Array.isArray(content)) {
    return content
      .map((piece) => (piece && piece.type === 'text' && typeof piece.text === 'string' ? piece.text : ''))
      .filter((text) => text.length > 0)
      .join('\n');
  }
  return content == null ? '' : JSON.stringify(content);
}

const text = (value) => (typeof value === 'string' ? value : '');

// Claude Code's standard model windows. A session can override these, so a
// fallback is always marked approximate. Never infer a window for an alias.
// https://code.claude.com/docs/en/model-config
function modelWindow(model) {
  if (/\[1m\]$/i.test(model)) return 1000000;
  if (/^claude-(?:sonnet-5|opus-(?:4-[789]|5)|haiku-5-5|fable)(?:-|$)/.test(model)) return 1000000;
  if (/^claude-(?:(?:sonnet|opus|haiku)-4|3-5)(?:-|$)/.test(model)) return 200000;
  return null;
}

const validCount = (n) => Number.isSafeInteger(n) && n >= 0;

function recordUsage(feed, entry) {
  const message = entry.message || {};
  const model = text(message.model);
  if (model && model !== feed.model && model !== '<synthetic>') {
    feed.model = model;
    const limit = modelWindow(model);
    feed.context = { used: null, limit, estimated: limit !== null };
  }
  const usage = message.usage;
  const reported = message.context_window_size ?? usage?.context_window_size ?? entry.context_window?.context_window_size;
  if (validCount(reported) && reported > 0) {
    feed.context.limit = reported;
    feed.context.estimated = false;
  }
  if (!usage || model === '<synthetic>') return;
  // One request's input, not the sum of all requests since the session began.
  const inputs = [usage.input_tokens, usage.cache_read_input_tokens ?? 0, usage.cache_creation_input_tokens ?? 0];
  const used = inputs.reduce((sum, n) => sum + (validCount(n) ? n : NaN), 0);
  feed.context.used = validCount(used) ? used : null;
  if (feed.context.estimated && used > feed.context.limit) {
    // An extended session may share its model ID with the standard window.
    feed.context.limit = null;
    feed.context.estimated = false;
  }
}

function toolLine(name, input) {
  const given = input && typeof input === 'object' ? input : {};
  if (name === 'Bash') return { kind: 'command', text: text(given.command) };
  if (name === 'Read' || name === 'Edit' || name === 'Write') return { kind: 'tool', name, text: text(given.file_path) };
  if (name === 'Glob' || name === 'Grep') {
    return { kind: 'tool', name, text: text(given.pattern) + (text(given.path) ? ` in ${given.path}` : '') };
  }
  const tool = { kind: 'tool', name, text: JSON.stringify(given) };
  if (name === 'Agent' || name === 'Task') {
    tool.summary = text(given.description) || text(given.name) || text(given.subagent_type) || 'Subagent';
  } else if (name.startsWith('mcp__')) {
    tool.summary = text(given.query) || 'Show arguments';
  }
  return tool;
}

/**
 * A feed for one session. `push(text)` takes the next piece of the transcript, cut anywhere,
 * and answers the lines it completed.
 */
export function createTerminalFeed() {
  let rest = '';
  const toolNames = new Map();
  const feed = {
    skippedLines: 0,
    lastActivity: null,
    model: '',
    context: { used: null, limit: null, estimated: false },
    agents: new Map(),
    servers: new Set(),
    push(piece) {
      const lines = [];
      const parts = (rest + String(piece)).split('\n');
      rest = parts.pop();
      for (const part of parts) {
        if (part.trim() === '') continue;
        let entry;
        try {
          entry = JSON.parse(part);
        } catch {
          feed.skippedLines += 1;
          continue;
        }
        if (!entry || typeof entry !== 'object' || Array.isArray(entry)) {
          feed.skippedLines += 1;
          continue;
        }
        if (entry.isMeta || entry.isSidechain) continue;
        if (entry.type === 'system' && entry.subtype === 'compact_boundary') feed.context.used = null;
        if (entry.type !== 'user' && entry.type !== 'assistant') continue;
        const time = Date.parse(text(entry.timestamp)) / 1000;
        if (Number.isFinite(time)) feed.lastActivity = time;
        const add = (line) => lines.push(Number.isFinite(time) ? { ...line, time } : line);
        if (entry.type === 'assistant') recordUsage(feed, entry);
        const content = entry.message && entry.message.content;
        if (typeof content === 'string') {
          if (content) add({ kind: entry.type === 'user' ? 'order' : 'say', text: content });
          continue;
        }
        if (!Array.isArray(content)) continue;
        for (const block of content) {
          if (!block || typeof block !== 'object') continue;
          if (block.type === 'text' && typeof block.text === 'string' && block.text) {
            add({ kind: entry.type === 'user' ? 'order' : 'say', text: block.text });
          } else if (block.type === 'tool_use') {
            const name = String(block.name || '');
            if (typeof block.id === 'string') toolNames.set(block.id, name);
            const tool = toolLine(name, block.input);
            const server = /^mcp__(.+?)__/.exec(name);
            if (server) feed.servers.add(server[1]);
            if ((name === 'Agent' || name === 'Task') && typeof block.id === 'string' && !feed.agents.has(block.id)) {
              feed.agents.set(block.id, {
                name: tool.summary, background: block.input?.run_in_background === true, state: 'Requested',
              });
            }
            add(tool);
          } else if (block.type === 'tool_result') {
            const agent = feed.agents.get(block.tool_use_id);
            if (agent) agent.state = block.is_error === true ? 'Failed' : agent.background ? 'Launched' : 'Returned';
            const output = flatten(block.content);
            if (!output) continue;
            add({ kind: 'output', text: output, error: block.is_error === true, quiet: FILE_TOOLS.has(toolNames.get(block.tool_use_id)) });
          }
        }
      }
      return lines;
    },
  };
  return feed;
}

/** The first `keep` lines of an output, and the rest for a fold. Nothing is dropped. */
export function foldOutput(output, keep) {
  const lines = String(output).split('\n');
  if (lines.length <= keep) return { shown: lines.join('\n'), hidden: '', hiddenLines: 0 };
  const kept = Math.max(0, keep);
  return { shown: lines.slice(0, kept).join('\n'), hidden: lines.slice(kept).join('\n'), hiddenLines: lines.length - kept };
}
