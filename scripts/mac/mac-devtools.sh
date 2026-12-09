#!/bin/bash
# Reinstall Apple's Command Line Tools on the Mac (Catalina -> CLT 12.4). Needs sudo.
F=/tmp/.com.apple.dt.CommandLineTools.installondemand.in-progress
touch "$F"
LABEL=$(softwareupdate -l 2>/dev/null | sed -n 's/^\* Label: \(Command Line Tools.*\)$/\1/p' | tail -1)
echo "Installing: ${LABEL:-<none found>}"
[ -n "$LABEL" ] && sudo softwareupdate -i "$LABEL" --verbose
rm -f "$F"
sudo xcode-select -s /Library/Developer/CommandLineTools
clang --version | head -1 && git --version && echo DEVTOOLS-OK
