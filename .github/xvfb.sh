#!/bin/bash
# What Qt and Chromium need on GitHub's Ubuntu, and a display.
set -e
sudo apt-get update -q
sudo apt-get install -yq --no-install-recommends xvfb xauth libegl1 libgl1 libopengl0 \
  libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0 \
  libxcb-render-util0 libxcb-shape0 libxcb-xinerama0 libxcb-xkb1 libnss3 libxcomposite1 \
  libxdamage1 libxrandr2 libxtst6 libxkbfile1 libasound2t64 libgbm1 libdbus-1-3 libfontconfig1
