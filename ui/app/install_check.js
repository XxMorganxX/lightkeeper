// Whether install.sh may put its app where one of the same name already stands. It may only when
// that one is this checkout's own earlier build. Any other app, a second Lightkeeper included, is
// somebody's, so it is named and left alone unless the person says --replace.
//
//   node app/install_check.js TARGET.app UI_DIR [--replace]     exit 0: go ahead; exit 1: why not
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

/** The one line install.sh writes into its app: which checkout's code the app runs. */
export function loaderLine(uiDir) {
  return `import ${JSON.stringify(pathToFileURL(path.join(uiDir, 'electron', 'main.js')).href)};`;
}

/** Why the app at `target` must not be replaced by one that runs `uiDir`, or null when it may be. */
export function whyNotReplace(target, uiDir) {
  let found;
  try {
    found = fs.lstatSync(target);
  } catch (err) {
    if (err.code === 'ENOENT') return null;
    return `${target} could not be read (${err.code}).`;
  }
  // Removing a link's target or a plain file of this name is never what an install means.
  if (!found.isDirectory()) return `${target} is there and is not an app this script built.`;
  let loader;
  try {
    loader = fs.readFileSync(path.join(target, 'Contents', 'Resources', 'app', 'main.js'), 'utf8');
  } catch {
    return `${target} is another app of the same name.`;
  }
  if (loader.split('\n').includes(loaderLine(uiDir))) return null;
  const other = /^import "(file:[^"]+)";$/m.exec(loader);
  return other
    ? `${target} is a Lightkeeper app that runs another copy of the code: ${fileURLToPath(other[1]).replace(/\/electron\/main\.js$/, '')}`
    : `${target} is another app of the same name.`;
}

if (process.argv[1] && import.meta.url === pathToFileURL(fs.realpathSync(process.argv[1])).href) {
  const [target, uiDir, flag] = process.argv.slice(2);
  const why = whyNotReplace(target, uiDir);
  if (why && flag !== '--replace') {
    process.stderr.write(`${why}\nNothing was changed. To keep both, give this one another name (app.name in ui/config.json).\nTo replace it, run this again with --replace.\n`);
    process.exit(1);
  }
}
