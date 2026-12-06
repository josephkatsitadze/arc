#!/usr/bin/env bash
# Builds the downloadable ARC for macOS (Apple Silicon): a self-contained ARC.app and a .dmg.
#
# The app carries its own Python 3.12, the engine and its pinned dependencies (from engine/uv.lock),
# and the pretrained Essentia models, in ARC.app/Contents/Resources/engine. Nothing has to be
# installed on the user's Mac; FFmpeg stays optional (only previews and rare formats use it).
#
# Needs: uv, Node/npm, Rust; the models downloaded once (cd engine && uv run python -m djint models download).
# Output: dist/ARC-<version>-macos-arm64.dmg
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BUILD="$ROOT/build/macos"
RUNTIME="$BUILD/engine"
VERSION="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$ROOT/ui/src-tauri/tauri.conf.json")"
DMG="$ROOT/dist/ARC-$VERSION-macos-arm64.dmg"
MODELS="${DJINT_MODELS:-$HOME/Library/Application Support/ARC DJ/models}"

[[ "$(uname -m)" == arm64 ]] || { echo "build on an Apple Silicon Mac"; exit 1; }
[[ -d "$MODELS/feature-extractors" ]] || { echo "models missing in $MODELS: run 'uv run python -m djint models download' in engine/"; exit 1; }

echo "== 1/5 Python runtime"
rm -rf "$BUILD" && mkdir -p "$RUNTIME"
uv python install 3.12 >/dev/null 2>&1 || true   # already installed is fine
PYHOME="$(cd "$(dirname "$(uv python find --no-project --managed-python 3.12)")/.." && pwd -P)"
cp -Rp "$PYHOME" "$RUNTIME/python"
rm -f "$RUNTIME/python/lib/python3.12/EXTERNALLY-MANAGED"
# uv writes its own install path into sysconfig; put back the neutral prefix the runtime was built with
sed -i '' "s|$PYHOME|/install|g" "$RUNTIME/python/lib/python3.12/_sysconfigdata__darwin_darwin.py"
# and records it as the library's install name: use the relocatable form (the binary loads it via @executable_path)
install_name_tool -id @rpath/libpython3.12.dylib "$RUNTIME/python/lib/libpython3.12.dylib" 2>/dev/null
codesign --force --sign - "$RUNTIME/python/lib/libpython3.12.dylib"
PY="$RUNTIME/python/bin/python3.12"

echo "== 2/5 Engine and pinned dependencies"
(cd "$ROOT/engine" && uv export --frozen --extra analysis --no-dev --no-hashes --no-emit-project -o "$BUILD/requirements.txt" >/dev/null)
uv pip install --quiet --python "$PY" --break-system-packages -r "$BUILD/requirements.txt"
uv pip install --quiet --python "$PY" --break-system-packages --no-deps --reinstall "$ROOT/engine"

# console scripts carry this machine's paths in their first line, and the app does not use them
find "$RUNTIME/python/bin" -type f ! -name 'python3*' -delete
find "$RUNTIME/python/bin" -type l ! -exec test -e {} \; -delete   # links to the removed tools
find "$RUNTIME/python/lib/python3.12/site-packages" -name direct_url.json -delete

echo "== 3/5 Models (checked against the pinned SHA-256)"
mkdir -p "$RUNTIME/models"
cp -Rp "$MODELS/feature-extractors" "$MODELS/classification-heads" "$RUNTIME/models/"
DJINT_MODELS="$RUNTIME/models" DJINT_HOME="$BUILD/home" "$PY" -m djint models verify
rm -rf "$BUILD/home"
cat > "$RUNTIME/models/LICENCE.txt" <<'EOF'
Pretrained models by the Music Technology Group, Universitat Pompeu Fabra (https://essentia.upf.edu/models/).
Licence: Creative Commons Attribution-NonCommercial-ShareAlike 4.0 (CC BY-NC-SA 4.0).
They are included unmodified, for personal, non-commercial use.
EOF

echo "== 4/5 ARC.app"
find "$RUNTIME" -name __pycache__ -type d -prune -exec rm -rf {} +
# precompiled, with paths recorded relative to the app, so nothing of this machine is in the bytecode
"$PY" -m compileall -q -j 0 -s "$RUNTIME/" -p "ARC.app/Contents/Resources/engine/" "$RUNTIME/python/lib/python3.12" >/dev/null || true
if grep -rlq --binary-files=binary "$HOME" "$RUNTIME"; then
  echo "refusing to bundle: these files contain $HOME:"; grep -rl --binary-files=binary "$HOME" "$RUNTIME" | head; exit 1
fi
# map this machine's paths out of the compiled app (Rust records source paths for panic messages)
export RUSTFLAGS="--remap-path-prefix=$HOME/.cargo=cargo --remap-path-prefix=$HOME/.rustup=rustup --remap-path-prefix=$ROOT=arc"
(cd "$ROOT/ui" && npm ci --silent && npx tauri build --bundles app)
APP="$ROOT/ui/src-tauri/target/release/bundle/macos/ARC.app"
rm -rf "$APP/Contents/Resources/engine"
ditto "$RUNTIME" "$APP/Contents/Resources/engine"
# ad-hoc signature over the whole bundle (no Apple Developer ID: see README, "Opening ARC the first time")
codesign --force --sign - "$APP"
codesign --verify --strict "$APP"
if grep -rlq --binary-files=binary "$HOME" "$APP"; then
  echo "refusing to package: these files in ARC.app contain $HOME:"; grep -rl --binary-files=binary "$HOME" "$APP" | head; exit 1
fi

echo "== 5/5 Disk image"
STAGE="$BUILD/dmg"
mkdir -p "$STAGE" "$ROOT/dist"
ditto "$APP" "$STAGE/ARC.app"
ln -s /Applications "$STAGE/Applications"
rm -f "$DMG"
hdiutil create -quiet -volname "ARC $VERSION" -srcfolder "$STAGE" -fs HFS+ -format ULMO "$DMG"
(cd "$(dirname "$DMG")" && shasum -a 256 "$(basename "$DMG")" | tee "$(basename "$DMG").sha256")   # file name only, no local path
du -h "$APP" | tail -1
ls -lh "$DMG"
