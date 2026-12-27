#!/bin/sh
# Builds Lightkeeper.app and installs it where Launchpad and Spotlight find it. Optional: the page
# works in any browser. Run from anywhere: `npm run install-app` in ui/, or `sh ui/app/install.sh`.
# It replaces its own earlier build and nothing else. An app of the same name that it did not build
# from this checkout stays, unless you say --replace.
#
# The app runs this checkout's code in place: the bundle holds
# Electron's runtime, the icon, and a loader that imports ui/electron/main.js from here. After a
# git pull, quit and reopen the app. After moving the checkout, run this again.
set -eu

ui_dir=$(cd "$(dirname "$0")/.." && pwd)
electron_app="$ui_dir/node_modules/electron/dist/Electron.app"
build_dir="$ui_dir/dist"
replace="${1:-}"
if [ -n "$replace" ] && [ "$replace" != "--replace" ]; then
  echo "Usage: sh ui/app/install.sh [--replace]" >&2
  exit 2
fi

if [ "$(uname -s)" != "Darwin" ]; then
  echo "Lightkeeper.app is for macOS." >&2
  exit 1
fi

if [ ! -d "$ui_dir/node_modules/electron" ]; then
  echo "Electron is not installed in $ui_dir; running npm install."
  (cd "$ui_dir" && npm install --no-audit --no-fund)
fi
# The electron package fetches its runtime with its own install.js. This release declares no
# install script, so npm does not run it: run it here when the runtime is missing.
if [ ! -d "$electron_app" ]; then
  echo "Fetching the Electron runtime."
  (cd "$ui_dir" && node node_modules/electron/install.js)
fi
if [ ! -d "$electron_app" ]; then
  echo "The Electron runtime is still missing at $electron_app." >&2
  exit 1
fi

# The name is in config.json. The bundle id is your setting page.bundle_id, or the one shipped there.
name=$(node -e 'process.stdout.write(JSON.parse(require("fs").readFileSync(process.argv[1], "utf8")).app.name)' "$ui_dir/config.json")
bundle_id=$(node --input-type=module -e 'const { readConfigs } = await import(process.argv[1]); process.stdout.write(readConfigs().ui.app.bundle_id)' "$ui_dir/server/owner_settings.js")
app="$build_dir/$name.app"
if [ -w /Applications ]; then target_dir=/Applications; else target_dir="$HOME/Applications"; fi
target="$target_dir/$name.app"
may_replace() { node "$ui_dir/app/install_check.js" "$target" "$ui_dir" $replace; }
may_replace

rm -rf "$app"
mkdir -p "$build_dir"
ditto "$electron_app" "$app"

plist="$app/Contents/Info.plist"
buddy=/usr/libexec/PlistBuddy
"$buddy" -c "Set :CFBundleName $name" "$plist"
"$buddy" -c "Set :CFBundleDisplayName $name" "$plist"
"$buddy" -c "Set :CFBundleIdentifier $bundle_id" "$plist"
"$buddy" -c "Set :CFBundleIconFile $name.icns" "$plist"
# Only Electron's demo app is checked against this; the demo app is removed below.
"$buddy" -c "Delete :ElectronAsarIntegrity" "$plist" 2>/dev/null || true

resources="$app/Contents/Resources"
rm -f "$resources/electron.icns" "$resources/default_app.asar"
cp "$ui_dir/app/Lightkeeper.icns" "$resources/$name.icns"

# The loader: Electron runs Resources/app, which imports the checkout's main process. The
# package name is lightkeeper-page, as in ui/package.json, and there is no productName (Electron names the settings
# folder after it), so the app shares its settings and its one-window lock with `npm start`.
# The Dock and menu bar take the name from the bundle and from main.js.
mkdir "$resources/app"
node -e '
  const fs = require("fs");
  const path = require("path");
  const { pathToFileURL } = require("url");
  const [uiDir, appDir, name] = process.argv.slice(1);
  const main = pathToFileURL(path.join(uiDir, "electron", "main.js")).href;
  fs.writeFileSync(path.join(appDir, "package.json"), JSON.stringify({ name: "lightkeeper-page", private: true, type: "module", main: "main.js" }, null, 2) + "\n");
  fs.writeFileSync(path.join(appDir, "main.js"), "// Written by ui/app/install.sh: runs the Lightkeeper checkout this app was installed from.\nimport " + JSON.stringify(main) + ";\n");
' "$ui_dir" "$resources/app" "$name"

# The Info.plist and resources changed, so seal the bundle again (ad hoc: built here, for here).
codesign --force --deep --sign - "$app" >/dev/null 2>&1
codesign --verify --deep --strict "$app"

mkdir -p "$target_dir"
if pgrep -f "$target/Contents/MacOS/" >/dev/null 2>&1; then
  echo "$name is running from $target. Quit it, then run this again." >&2
  exit 1
fi
# Again: the build took a while, and this is the line that cannot be taken back.
may_replace
rm -rf "$target"
ditto "$app" "$target"
rm -rf "$app"

# Tell Launch Services about it now rather than at its next scan, so Launchpad shows it.
lsregister=/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister
[ -x "$lsregister" ] && "$lsregister" -f "$target" >/dev/null 2>&1 || true

echo "Installed $target"
echo "It runs the code in $ui_dir. After a git pull, quit and reopen it."
