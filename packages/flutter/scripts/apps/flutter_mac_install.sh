#!/usr/bin/env bash
set -euo pipefail

# Configure Flutter development toolchain on macOS.
# Designed to run after `brew install --cask flutter` (via `./setup setup flutter --apply`)
# or standalone when Flutter and Homebrew are already installed.

flutter_path="$(command -v flutter || true)"
if [[ -z "$flutter_path" ]]; then
  echo "flutter is not on PATH. Install it with: brew install --cask flutter" >&2
  exit 1
fi

brew_prefix="$(brew --prefix 2>/dev/null || true)"
if [[ -n "$brew_prefix" && -x "$brew_prefix/bin/flutter" && "$flutter_path" != "$brew_prefix/bin/flutter" ]]; then
  echo "Warning: active flutter ($flutter_path) differs from Homebrew flutter ($brew_prefix/bin/flutter)." >&2
  echo "Ensure $brew_prefix/bin appears earlier in PATH if you want the Homebrew-managed SDK." >&2
fi

# CocoaPods is used by iOS and macOS Flutter plugins. Prefer Homebrew over macOS system Ruby gem.
if brew list --formula cocoapods >/dev/null 2>&1; then
  echo "CocoaPods is already installed via Homebrew."
else
  echo "Installing CocoaPods via Homebrew..."
  HOMEBREW_NO_ASK=1 brew install cocoapods
fi

# Check Xcode installation for macOS/iOS native builds.
xcode_app="${XCODE_APP:-/Applications/Xcode.app}"
xcode_dev_dir="$xcode_app/Contents/Developer"
if [[ -d "$xcode_dev_dir" ]]; then
  active_dev_dir="$(xcode-select -p 2>/dev/null || true)"
  if [[ "$active_dev_dir" != "$xcode_dev_dir" ]]; then
    if sudo -n true 2>/dev/null; then
      sudo xcode-select --switch "$xcode_dev_dir"
      sudo xcodebuild -runFirstLaunch
    else
      echo "Note: Xcode is installed at $xcode_app, but xcode-select points to '${active_dev_dir:-<unset>}'."
      echo "Run the following commands to finish Xcode setup:"
      echo "  sudo xcode-select --switch \"$xcode_dev_dir\""
      echo "  sudo xcodebuild -runFirstLaunch"
    fi
  else
    echo "Xcode developer directory is already configured: $active_dev_dir"
  fi
else
  echo "Note: Xcode is not installed at $xcode_app."
  echo "Install Xcode from the App Store to build/run macOS or iOS apps, then run:"
  echo "  sudo xcode-select --switch \"$xcode_dev_dir\""
  echo "  sudo xcodebuild -runFirstLaunch"
fi

# Enable macOS desktop target and verify SDK.
flutter config --enable-macos-desktop
flutter --version
flutter doctor || true
