#!/bin/bash
source "$(dirname "$0")/common.sh"
if [ "$extension" = dylib ]; then
    prefix="$(brew --prefix webp)"
    libs=(-I"$prefix/include" "$prefix/lib/libwebp.dylib")
else
    archive libwebp-1.6.0 https://storage.googleapis.com/downloads.webmproject.org/releases/webp/libwebp-1.6.0.tar.gz
    build_cmake libwebp-1.6.0 webp -DBUILD_SHARED_LIBS=OFF \
        -DWEBP_BUILD_ANIM_UTILS=OFF -DWEBP_BUILD_CWEBP=OFF -DWEBP_BUILD_DWEBP=OFF \
        -DWEBP_BUILD_GIF2WEBP=OFF -DWEBP_BUILD_IMG2WEBP=OFF -DWEBP_BUILD_VWEBP=OFF \
        -DWEBP_BUILD_WEBPINFO=OFF -DWEBP_BUILD_LIBWEBPMUX=OFF -DWEBP_BUILD_WEBPMUX=OFF \
        -DWEBP_BUILD_EXTRAS=OFF
    prefix="$work/webp"
    libs=(-I"$prefix/include" "$prefix/lib/libwebp.a" "$prefix/lib/libsharpyuv.a" -lm -pthread)
fi
"$cxx" -O3 -std=c++17 -fPIC "${shared[@]}" native/webp.cpp "${libs[@]}" -o "$work/bin/webp.$extension"
