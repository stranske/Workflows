#!/usr/bin/env bash
out="$1"
mkdir -p "$out"
cp -R "$(dirname "$0")/../level2/." "$out/"
