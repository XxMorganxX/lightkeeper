// Text from the service carries what senders and agents wrote. Bidirectional formatting
// characters (U+202A..U+202E, U+2066..U+2069, U+200E, U+200F, U+061C) can make a title or a
// prompt display in a different order than it reads to the agent, right next to the Release and
// Approve buttons; C0 and C1 controls can hide text. So, like the CLI (lightkeeper/control/view.py `visible`), the
// page and the notifications show them as visible escapes. Newlines, tabs and carriage returns
// stay, because prompts, notes and transcripts are multi-line.
//
// Shared by the page (web/lib/dom.js) and the Electron main process (via notification_rule.js).

const UNSAFE = /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f؜‎‏‪-‮⁦-⁩]/g;

function escape(character) {
  const code = character.charCodeAt(0);
  return code <= 0xff ? `\\x${code.toString(16).padStart(2, '0')}` : `\\u${code.toString(16).padStart(4, '0')}`;
}

export function visibleText(value) {
  if (value === null || value === undefined) return '';
  return String(value).replace(UNSAFE, escape);
}
