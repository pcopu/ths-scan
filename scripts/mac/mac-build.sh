#!/bin/bash
# Build the Mini-VCI drivers on the 2015 MacBook Pro (macOS 10.15, no admin needed).
# Run from Windows:  ssh user@scan-mac 'bash -s' < mac-build.sh
set -uo pipefail
mkdir -p ~/camry ~/camry/reports
exec > >(tee -a ~/camry/build.log) 2>&1
echo "=== mac-build $(date) ==="

# Rust (user-local)
if [ ! -x ~/.cargo/bin/cargo ]; then
  curl -fsSL https://sh.rustup.rs | sh -s -- -y --profile minimal --no-modify-path
fi
. ~/.cargo/env
rustc --version

# CMake (user-local, official universal binary)
if [ ! -x ~/camry/cmake/bin/cmake ]; then
  V=3.31.10
  curl -fsSL -o /tmp/cmake.tgz "https://github.com/Kitware/CMake/releases/download/v$V/cmake-$V-macos10.10-universal.tar.gz" \
    && mkdir -p ~/camry/cmake && tar -xzf /tmp/cmake.tgz -C ~/camry/cmake --strip-components=3 "cmake-$V-macos10.10-universal/CMake.app/Contents" \
    && rm /tmp/cmake.tgz
fi
export PATH="$HOME/camry/cmake/bin:$PATH"
cmake --version | head -1

# rmvci
[ -d ~/camry/rmvci ] || git clone https://github.com/FletcherD/rmvci ~/camry/rmvci
( cd ~/camry/rmvci || exit 1; git pull -q; cargo build --release --workspace ) \
  && echo "RMVCI: OK" || echo "RMVCI: FAILED"

# libMVCI
[ -d ~/camry/libMVCI ] || git clone https://github.com/aselafernando/libMVCI ~/camry/libMVCI
( cd ~/camry/libMVCI || exit 1; git pull -q; cmake -S . -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build ) \
  && echo "LIBMVCI: OK" || echo "LIBMVCI: FAILED"
echo "=== done $(date) ==="
