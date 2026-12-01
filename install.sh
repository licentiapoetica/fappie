#!/bin/sh
# Link the plugin into Snappie's plugins folder. Only f0ckm.py is needed there: it finds the
# dialog next to the real file. Snappie notices changes by itself.
set -eu

here=$(cd "$(dirname "$0")" && pwd -P)
plugins="${XDG_DATA_HOME:-$HOME/.local/share}/snappie/plugins"
target="$plugins/f0ckm.py"

mkdir -p "$plugins"
if [ -e "$target" ] && [ ! -L "$target" ]; then
    echo "$target already exists and isn't a link. Move it away first." >&2
    exit 1
fi
ln -sfn "$here/f0ckm.py" "$target"
echo "Installed. In Snappie: Settings → Uploads → Add → f0ckm…"
