#!/bin/sh
# Renders app/icon.svg to app/Lightkeeper.icns. Run it after changing the icon, and commit both.
# The install does not run it: the .icns is checked in, so a machine without Chrome can install.
# Needs macOS (sips, iconutil) and Google Chrome.
set -eu

here=$(cd "$(dirname "$0")" && pwd)
chrome="${CHROME:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome}"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

printf '<!doctype html><html><body style="margin:0;background:transparent">%s</body></html>' \
  "$(cat "$here/icon.svg")" > "$work/icon.html"
"$chrome" --headless=new --disable-gpu --hide-scrollbars --default-background-color=00000000 \
  --window-size=1024,1024 --screenshot="$work/icon-1024.png" "file://$work/icon.html" >/dev/null 2>&1

set_dir="$work/Lightkeeper.iconset"
mkdir "$set_dir"
for size in 16 32 128 256 512; do
  sips -z "$size" "$size" "$work/icon-1024.png" --out "$set_dir/icon_${size}x${size}.png" >/dev/null
  double=$((size * 2))
  sips -z "$double" "$double" "$work/icon-1024.png" --out "$set_dir/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$set_dir" -o "$here/Lightkeeper.icns"
echo "wrote $here/Lightkeeper.icns"
