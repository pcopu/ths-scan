#!/bin/bash
# On the Mac: wait (max 40 min) for working Command Line Tools, then build the
# drivers and run the cable-only check. Output: ~/camry/wait-build.log
# Run from Windows:  ssh user@scan-mac 'bash -s' < mac-wait-and-build.sh
LOG=~/camry/wait-build.log
mkdir -p ~/camry
echo "=== wait start $(date)" >> "$LOG"
for i in $(seq 1 240); do
  if xcrun --find clang >/dev/null 2>&1 && git --version >/dev/null 2>&1; then
    echo "devtools OK after $((i*10))s" >> "$LOG"; break
  fi
  sleep 10
done
if ! xcrun --find clang >/dev/null 2>&1; then echo "DEVTOOLS-TIMEOUT" | tee -a "$LOG"; exit 1; fi

bash ~/camry/mac-build.sh >/dev/null 2>&1
grep -E "^(RMVCI|LIBMVCI):" ~/camry/build.log | tail -2 | tee -a "$LOG"

. ~/.cargo/env
( cd ~/camry/cable-check && cargo build --release -q ) >> "$LOG" 2>&1 \
  && ~/camry/cable-check/target/release/cable-check 2>&1 | tee -a "$LOG" \
  || echo "CABLE-CHECK build failed" | tee -a "$LOG"
echo "=== wait end $(date)" >> "$LOG"
