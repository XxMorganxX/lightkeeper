// The page's config with every path filled in that it leaves empty. Each is a place in Lightkeeper's own
// folder (LIGHTKEEPER_HOME), so none is written down in a config file; a test names its own.
import fs from 'node:fs';
import path from 'node:path';

import { findHome, serviceAddress } from '../../lightkeeper/common/home.js';

const KEY_FILES = {
  approver_key_file: 'page',
  sender_key_file: 'page-add',
};

export function withPlaces(config, home = findHome()) {
  const filled = {
    ...config,
    service: config.service ?? serviceAddress(home),
    refusal_log_file: config.refusal_log_file ?? home.refusals_file,
    visual_reports_folder: config.visual_reports_folder ?? home.visual_reports,
    ...(config.action_diagnostics && { action_diagnostics: { ...config.action_diagnostics,
      trace_file: config.action_diagnostics.trace_file ?? path.join(path.dirname(home.refusals_file), 'action-diagnostics.jsonl') } }),
    issued_keys: config.issued_keys ?? home.issued_keys,
    ...whoWeAre(config, home),
  };
  for (const [name, file] of Object.entries(KEY_FILES)) filled[name] = config[name] ?? home.key_file(file);
  return filled;
}

/** What setup wrote down about this machine, or null before it did. */
function identityIn(home) {
  try {
    return JSON.parse(fs.readFileSync(home.identity_file, 'utf8'));
  } catch {
    return null;
  }
}

const text = (value) => (typeof value === 'string' ? value : null);

/** What setup called this machine, or null before it did. */
export const machineName = (home) => text(identityIn(home)?.name);

/** That name, and the host it joined as you would type it after ssh. Null for what is not known. */
function whoWeAre(config, home) {
  const said = identityIn(home);
  return {
    this_machine: config.this_machine ?? text(said?.name),
    joined_host: config.joined_host ?? (said?.role === 'joined' ? text(said.host?.ssh) : null),
  };
}
