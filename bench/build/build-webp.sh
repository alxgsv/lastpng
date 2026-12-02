#!/bin/bash
source "$(dirname "$0")/common.sh"
if [ "$extension" = dylib ]; then
    prefix="$(brew --prefix webp)"
    libs=(-I"$prefix/include" "$prefix/lib/libwebp.dylib")
else
    libs=(-lwebp)
fi
"$cxx" -O3 -std=c++17 -fPIC "${shared[@]}" native/webp.cpp "${libs[@]}" -o "$work/bin/webp.$extension"
