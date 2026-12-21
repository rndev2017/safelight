#!/bin/bash
# Local user install. No sudo, shell profile edits or dependency on a browser.
set -euo pipefail
cd "$(dirname "$0")"
src="$PWD"
if [[ "$(uname -s)" != Darwin ]]; then echo "Run this installer on a Mac."; exit 1; fi
if ! xcode-select -p >/dev/null 2>&1 || ! xcrun --find clang >/dev/null 2>&1; then
  echo "Install the Apple Command Line Tools in the prompt, then reopen Install.command."
  xcode-select --install || true
  exit 1
fi
if [[ "$(sysctl -n hw.optional.arm64 2>/dev/null || true)" == 1 && "$(uname -m)" != arm64 ]]; then
  exec /usr/bin/arch -arm64 /bin/bash "$src/Install.command"
fi
root="$HOME/Library/Application Support/Safelight"
mkdir -p "$root" "$HOME/Applications"
log="$root/install.log"
exec > >(tee "$log") 2>&1
target="$HOME/Applications/Safelight.app"
if [[ -e "$target" && ! -f "$target/Contents/Resources/SafelightBeta" ]]; then
  echo "Another app already exists at $target. Move it before installing."; exit 1
fi
build="$(mktemp -d "$root/build.XXXXXXXX")"
scratch="$(mktemp -d "$root/tools.XXXXXXXX")"
trap 'echo "Setup stopped at line $LINENO. See $log"' ERR
trap 'rm -rf "$scratch"' EXIT
export CARGO_HOME="$scratch/cargo" RUSTUP_HOME="$scratch/rust" CARGO_TARGET_DIR="$scratch/target"
export UV_CACHE_DIR="$scratch/cache" UV_PYTHON_INSTALL_DIR="$build/python"
export PATH="$CARGO_HOME/bin:$scratch:/usr/bin:/bin:/usr/sbin:/sbin"
export RUSTUP_TOOLCHAIN=1.99.1 CARGO_BUILD_JOBS=3 UV_LINK_MODE=copy
unset ARCHFLAGS PYTHONHOME PYTHONPATH VIRTUAL_ENV UV_PROJECT_ENVIRONMENT QT_PLUGIN_PATH
arch="$(uname -m)"
case "$arch" in
 arm64)
 rust=aarch64
 rustsha=217d1f3386b158fa54c14e234bf59b060abfb955d511e2603e94ace0467796f8
 wheel=https://files.pythonhosted.org/packages/11/e6/4aa347863e6dfd61e834e529ea8b0d16e357cc798ced8af406cc13cb1f35/uv-0.13.15-py3-none-macosx_11_0_arm64.whl
 wheelsha=ad07db18d9b73584fdd080232756121175c8444f09a1c2198c5652f5ff28a796 ;;
 x86_64)
 rust=x86_64
 rustsha=f97e49b1b02ec47930267463c8f1167971e1cef8b664ef98eabb891cdd420d40
 wheel=https://files.pythonhosted.org/packages/56/40/51cc69e0b10352e7904b3fa2e578449d829326d49e7ad29a1d5e0c49673e/uv-0.13.15-py3-none-macosx_10_12_x86_64.whl
 wheelsha=c3ca48aa0e7c8a9af3af6317f4e9c7be139df337a0bb3c6259512cc650f18680 ;;
 *) echo "Unknown CPU"; exit 1 ;;
esac
fetch() {
  curl --fail --silent --show-error --location --retry 3 "$1" -o "$2"
  [[ "$(shasum -a 256 "$2" | cut -d' ' -f1)" == "$3" ]] || { echo "Checksum failed for $2"; exit 1; }
}
echo "1/5   Preparing private build tools for $arch"
fetch "$wheel" "$scratch/uv.whl" "$wheelsha"
unzip -p "$scratch/uv.whl" '*/scripts/uv' > "$scratch/uv"
chmod +x "$scratch/uv"
fetch "https://static.rust-lang.org/rustup/archive/1.29.4/$rust-apple-darwin/rustup-init" "$scratch/rustup-init" "$rustsha"
chmod +x "$scratch/rustup-init"
"$scratch/rustup-init" -y --no-modify-path --profile minimal --default-toolchain 1.99.1
echo "2/5   Copying Safelight source"
mkdir -p "$build/source"
tar --exclude='__pycache__' --exclude='negpy_core/target' -cf - \
  negpy negpy_core pyproject.toml uv.lock VERSION README.md LICENSE NOTICE.md media gear icc crosstalk docs \
  safelight_app safelight_desktop.py safelight_review.py safelight_shortcuts.py safelight_marks.py safelight_print.py safelight_print_ui.py safelight_archive.py safelight_import.py safelight_engine.py safelight_feedback.py safelight_view.py check_engine.py check_desktop.py Newsreader.ttf Newsreader-OFL.txt \
  | tar -xf - -C "$build/source"
cd "$build/source"
echo "3/5   Building NegPy with Python 3.13 and Rust. This may take several minutes."
uv python install 3.13 --no-bin
uv sync --no-dev --managed-python --python 3.13 --frozen
echo "4/5   Testing negative conversion and the desktop interface"
.venv/bin/python check_engine.py
.venv/bin/python check_desktop.py
echo "5/5   Installing the application"
app="$build/Safelight.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
echo "$build/source" > "$app/Contents/Resources/SafelightBeta"
cp "$src/Info.plist" "$app/Contents/"
plutil -lint "$app/Contents/Info.plist"
xcrun clang -fobjc-arc -framework Cocoa "$src/Launcher.m" -o "$app/Contents/MacOS/Safelight"
.venv/bin/python "$src/make_icon.py" "$scratch/Safelight.iconset"
iconutil -c icns "$scratch/Safelight.iconset" -o "$app/Contents/Resources/Safelight.icns"
cp "$app/Contents/Resources/Safelight.icns" "$root/Safelight.icns"
codesign --force --sign - "$app"
codesign --verify "$app"
if [[ -e "$target" ]]; then mv "$target" "$build/Previous.app"; fi
mv "$app" "$target"
echo "Installed at $target"
open "$target"
