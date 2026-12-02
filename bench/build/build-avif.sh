#!/bin/bash
source "$(dirname "$0")/common.sh"
if [ "$extension" = dylib ]; then
    prefix="$(brew --prefix libavif)"
else
    archive libavif-1.4.2 https://codeload.github.com/AOMediaCodec/libavif/tar.gz/refs/tags/v1.4.2
    build_cmake libavif-1.4.2 avif -DAVIF_CODEC_AOM=SYSTEM -DAVIF_LIBYUV=OFF -DAVIF_BUILD_APPS=OFF
    prefix="$work/avif"
fi
"$cxx" -O3 -std=c++17 -fPIC "${shared[@]}" native/avif.cpp -I"$prefix/include" -L"$prefix/lib" -lavif \
    -Wl,-rpath,"$prefix/lib" -o "$work/bin/avif-aom.$extension"
