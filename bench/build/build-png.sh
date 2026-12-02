#!/bin/bash
source "$(dirname "$0")/common.sh"
archive libpng-1.6.59 https://codeload.github.com/pnggroup/libpng/tar.gz/refs/tags/v1.6.59
archive zlib-ng-2.3.3 https://codeload.github.com/zlib-ng/zlib-ng/tar.gz/refs/tags/2.3.3
if [ "$extension" = dylib ]; then
    build_cmake zlib-ng-2.3.3 ng -DZLIB_COMPAT=ON -DZLIB_ENABLE_TESTS=OFF -DBUILD_SHARED_LIBS=ON
    zlib_prefix="$(brew --prefix zlib)"
    png_options=(-DPNG_STATIC=OFF)
else
    archive zlib-1.4 https://codeload.github.com/madler/zlib/tar.gz/refs/tags/v1.4
    (
        cd "$src/zlib-1.4"
        CFLAGS="-O3 -fPIC" ./configure --static --prefix="$work/zlib"
        make -j"$jobs" install
    )
    build_cmake zlib-ng-2.3.3 ng -DZLIB_COMPAT=ON -DZLIB_ENABLE_TESTS=OFF -DBUILD_SHARED_LIBS=OFF
    zlib_prefix="$work/zlib"
    png_options=(-DPNG_SHARED=OFF)
fi
for variant in zlib ng; do
    dep="$work/ng"
    if [ "$variant" = zlib ]; then dep="$zlib_prefix"; fi
    library="$dep/lib/libz.a"
    if [ "$extension" = dylib ]; then library="$dep/lib/libz.dylib"; fi
    build_cmake libpng-1.6.59 "png-$variant" -DPNG_TESTS=OFF -DPNG_TOOLS=OFF \
        "${png_options[@]}" -DZLIB_LIBRARY="$library" -DZLIB_INCLUDE_DIR="$dep/include"
    prefix="$work/png-$variant"
    if [ "$extension" = dylib ]; then
        libs=("$prefix/lib/libpng16.dylib" "$library")
    else
        libs=("$prefix/lib/libpng16.a" "$library" -Wl,-Map,"$work/bin/png-$variant.map")
    fi
    "$cxx" -O3 -std=c++17 -fPIC "${shared[@]}" native/png.cpp \
        -I"$prefix/include" -I"$dep/include" "${libs[@]}" -o "$work/bin/png-$variant.$extension"
done
