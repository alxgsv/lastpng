#!/bin/bash
source "$(dirname "$0")/common.sh"
prefix="$(uv run --locked python -c 'from libheif_binary import PACKAGE_DIR; print(PACKAGE_DIR)')"
library="$prefix/lib/libheif.so.1"
if [ "$extension" = dylib ]; then
    version="$(cat "$prefix/LIBVERSION")"
    library="$prefix/lib/libheif.$version.dylib"
    shared+=(-Wl,-headerpad_max_install_names)
fi
output="$work/bin/avif-aom.$extension"
"$cxx" -O3 -std=c++17 -fPIC "${shared[@]}" native/avif.cpp -I"$prefix/include" "$library" \
    -Wl,-rpath,"$prefix/lib" -o "$output"
if [ "$extension" = dylib ]; then
    install_name_tool -change @rpath/libheif.1.dylib "$library" "$output"
    codesign --force --sign - "$output"
fi
