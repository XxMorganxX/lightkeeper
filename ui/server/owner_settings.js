// What the page and the two passes beside it run by: the config each ships, with the owner's settings in it.
//
// They are read once, when a program starts. `lightkeeper up` starts it again when the file changes. A
// mistake in the file stops the program with every reason (`SettingsError`), as it stops every other part.
import fs from 'node:fs';

import { findHome } from '../../lightkeeper/common/home.js';
import { applySettings, loadSettings } from '../../lightkeeper/settings/load.js';
import { machineName } from './places.js';

const SHIPPED = { ui: '../config.json', triage: '../triage/config.json', research: '../research/config.json' };

/** `{ui, triage, research}`: each program takes the ones it goes by. */
export function readConfigs(environment = process.env) {
  const settings = loadSettings(null, environment);
  const configs = {};
  for (const [part, file] of Object.entries(SHIPPED)) {
    const shipped = JSON.parse(fs.readFileSync(new URL(file, import.meta.url), 'utf8'));
    configs[part] = applySettings(part, shipped, settings);
  }
  // Where a program is differs by machine, so it is not in a shipped config. Without this, claude is looked
  // for in the PATH that `up` hands over, which has the folder it was found in.
  const claude = settings.machine(machineName(findHome(environment)))?.programs?.claude;
  if (claude) {
    configs.ui.action_diagnostics.claude_bin = claude;
    configs.triage.classifier.claude_bin = claude;
    configs.research.proposer.model.claude_bin = claude;
    configs.research.visual_reports.claude_bin = claude;
    configs.research.learning_groups.model.claude_bin = claude;
  }
  return configs;
}
