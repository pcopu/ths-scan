#!/bin/bash
# Stop and disable background helpers on the MacBook Pro (reversible).
# Startup plists are moved into *.disabled folders beside their originals;
# ~/camry/lean-restore.sh moves them back. Needs sudo for /Library items.
set -u
PATTERN='adobe|macpaw|cleanmymac|teamviewer|valvesoftware|steam|epicgames|skype|amazon\.music|bluestacks|oracle\.java|google\.keystone|googleupdater|cisco\.anyconnect|tunnelbear|windscribe|homebrew\.mxcl\.(mysql|php|php56|php70|php@7\.1|nginx|dnsmasq)|vboxwebsrv'
UID_=$(id -u)
RESTORE=~/camry/lean-restore.sh
LOG=~/camry/lean.log
mkdir -p ~/camry
echo "=== mac-lean $(date)" | tee -a "$LOG"
[ -f "$RESTORE" ] || printf '#!/bin/bash\n# Undo mac-lean.sh: move plists back (reboot afterwards to start them).\n' > "$RESTORE"

sudo -v || { echo "sudo failed"; exit 1; }

disable_dir() {  # $1 = dir, $2 = launchctl domain, $3 = use sudo (yes/no)
  local dir="$1" domain="$2" s=""
  [ "$3" = yes ] && s="sudo"
  [ -d "$dir" ] || return
  local dest="$dir.disabled"
  $s mkdir -p "$dest"
  for f in "$dir"/*.plist; do
    [ -e "$f" ] || continue
    local b; b=$(basename "$f")
    echo "$b" | grep -qiE "$PATTERN" || continue
    $s launchctl bootout "$domain" "$f" 2>/dev/null
    $s mv "$f" "$dest/" && echo "disabled: $f" | tee -a "$LOG"
    echo "$s mv \"$dest/$b\" \"$dir/\"" >> "$RESTORE"
  done
}

disable_dir ~/Library/LaunchAgents   "gui/$UID_" no
disable_dir /Library/LaunchAgents    "gui/$UID_" yes
disable_dir /Library/LaunchDaemons   "system"    yes

echo "== stopping running processes" | tee -a "$LOG"
PROCS='Adobe|CCXProcess|CCLibrary|AGSService|AdobeIPCBroker|CleanMyMac|HealthMonitor|TeamViewer|steam_osx|Steam Helper|EpicGamesLauncher|Skype|Amazon Music|BlueStacks|bstservice|Java Updater|keystone|GoogleSoftwareUpdate|GoogleUpdater|vpnagentd|aciseagentd|ciscod|Cisco AnyConnect|TunnelBear|tbeard|tbeara|Windscribe|mysqld|php-fpm|nginx|dnsmasq|vboxwebsrv'
ps -Ao pid=,comm= | grep -E "$PROCS" | grep -v grep | while read -r pid comm; do
  echo "kill $pid $comm" | tee -a "$LOG"
  sudo kill "$pid" 2>/dev/null
done
sleep 3
left=$(ps -Ao pid=,comm= | grep -E "$PROCS" | grep -v grep)
[ -n "$left" ] && { echo "still running (forcing):"; echo "$left"; echo "$left" | awk '{print $1}' | xargs sudo kill -9 2>/dev/null; }
chmod +x "$RESTORE"
echo "LEAN-DONE (undo with: bash $RESTORE)" | tee -a "$LOG"
