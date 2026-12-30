#!/usr/bin/env bash

# Configure user preferences and Python before the steps that may require sudo.
config_dir=$(dirname -- "${BASH_SOURCE[0]}")
"${SETUP_PYTHON:-python3}" "$config_dir/imac_smb.py"
"${SETUP_REPO_ROOT:-$config_dir/../../../..}/setup" install pyyaml --apply

# Fix git: error: unable to locate xcodebuild
if [ "$(xcode-select -p)" != /Library/Developer/CommandLineTools ]; then
	sudo xcode-select --switch /Library/Developer/CommandLineTools/
fi

# Generate locate database
if [ ! -f /var/db/locate.database ]; then
	sudo launchctl load -w /System/Library/LaunchDaemons/com.apple.locate.plist
	echo locate database is going to be generated.
fi
