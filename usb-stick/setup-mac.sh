#!/usr/bin/env bash
# One-time setup for the Lubuntu USB stick on the 2015 MacBook Pro.
# Run in a terminal on the Mac:   bash /cdrom/setup-mac.sh
# Needs internet (Wi-Fi, USB Ethernet adapter, or phone USB tethering).
# Safe to run again: every step skips work that is already done.
set -euo pipefail

SRC="$(dirname "$(readlink -f "$0")")"   # where this script lives (the stick)
LOG="$HOME/setup-mac.log"
exec > >(tee -a "$LOG") 2>&1
echo "=== setup-mac.sh $(date) (files from $SRC) ==="

# The stick's FAT partition is mounted read-only at /cdrom; allow writes so the
# Tailscale key file can be deleted after use.
if mountpoint -q /cdrom 2>/dev/null; then
  sudo mount -o remount,rw /cdrom 2>/dev/null || true
fi

echo "== Updating package lists =="
sudo apt-get update

echo "== Broadcom Wi-Fi driver (only if this Mac needs it) =="
# BCM4360 (MacBook Air / some iMacs) needs the proprietary 'wl' driver.
# The 2015 MacBook Pro's BCM43602 works with the built-in brcmfmac driver.
if lspci -nn | grep -qiE '14e4:43a0'; then
  sudo apt-get install -y bcmwl-kernel-source || echo "Broadcom driver install failed; use Ethernet/tethering."
fi

echo "== Keep the Mac awake (lid closed, no suspend) =="
sudo mkdir -p /etc/systemd/logind.conf.d
printf '[Login]\nHandleLidSwitch=ignore\nHandleLidSwitchExternalPower=ignore\nHandleLidSwitchDocked=ignore\n' \
  | sudo tee /etc/systemd/logind.conf.d/no-sleep.conf >/dev/null
sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target

# Tailscale goes first, so remote access works even if a later build fails.
echo "== Tailscale =="
if ! command -v tailscale >/dev/null; then
  curl -fsSL https://tailscale.com/install.sh | sh
fi
sudo systemctl enable --now tailscaled
KEYFILE="$SRC/tailscale-authkey.txt"
if tailscale status >/dev/null 2>&1; then
  echo "Already logged in to Tailscale."
elif [ -s "$KEYFILE" ]; then
  echo ">>> Logging in to Tailscale with the auth key from $KEYFILE <<<"
  sudo install -m 600 "$KEYFILE" /root/ts-authkey
  sudo tailscale up --ssh --hostname=camry-mac --auth-key="file:/root/ts-authkey"
  # Key is no longer needed once logged in: remove both copies.
  sudo shred -u /root/ts-authkey
  shred -u "$KEYFILE" 2>/dev/null || rm -f "$KEYFILE" 2>/dev/null \
    || echo "NOTE: could not delete $KEYFILE from the stick; delete it by hand."
  echo "Auth key used and deleted."
else
  echo ">>> No tailscale-authkey.txt found. Open the login link below to add this Mac <<<"
  sudo tailscale up --ssh --hostname=camry-mac
fi

echo "== Base tools =="
sudo apt-get install -y python3-venv python3-pip can-utils screen tmux usbutils curl \
  git build-essential pkg-config libudev-dev cmake libssl-dev
sudo usermod -aG dialout "$USER"   # access to USB serial adapters (/dev/ttyUSB*)

echo "== Python OBD/UDS tools (venv at ~/obd) =="
[ -d "$HOME/obd" ] || python3 -m venv "$HOME/obd"
"$HOME/obd/bin/pip" install --upgrade pip
"$HOME/obd/bin/pip" install obd pyserial python-can udsoncan can-isotp

echo "== rmvci: Rust driver for the Mini-VCI (CAN + K-line) =="
# https://github.com/FletcherD/rmvci
if ! command -v cargo >/dev/null && [ ! -x "$HOME/.cargo/bin/cargo" ]; then
  curl -fsSL https://sh.rustup.rs | sh -s -- -y --profile minimal
fi
# shellcheck disable=SC1091
. "$HOME/.cargo/env"
[ -d "$HOME/rmvci" ] || git clone https://github.com/FletcherD/rmvci "$HOME/rmvci"
( cd "$HOME/rmvci" && cargo build --release --workspace && cargo test --workspace ) \
  && echo "rmvci: build + offline tests OK" \
  || echo "rmvci: build/test FAILED (see $LOG); Claude can fix this over SSH."

echo "== libMVCI: C J2534 library for the Mini-VCI (K-line only, backup) =="
# https://github.com/aselafernando/libMVCI
[ -d "$HOME/libMVCI" ] || git clone https://github.com/aselafernando/libMVCI "$HOME/libMVCI"
( cd "$HOME/libMVCI" && cmake -S . -B build -DCMAKE_BUILD_TYPE=Release \
    && cmake --build build && ctest --test-dir build ) \
  && echo "libMVCI: build + self-test OK" \
  || echo "libMVCI: build/test FAILED (see $LOG); Claude can fix this over SSH."

echo "== AGENTS.md for Claude/Codex =="
mkdir -p "$HOME/Desktop" "$HOME/reports"
if [ -f "$SRC/AGENTS.md" ]; then
  cp "$SRC/AGENTS.md" "$HOME/Desktop/AGENTS.md"
  cp "$SRC/AGENTS.md" "$HOME/AGENTS.md"   # also in ~ so an SSH agent finds it at once
fi

echo
echo "Done. From another device on your tailnet:  ssh $USER@camry-mac"
echo "Plug the Mini-VCI into the Mac and the car, then:  ls /dev/serial/by-id"
echo "Full log: $LOG"
