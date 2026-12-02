#!/bin/bash
source "$(dirname "$0")/common.sh"
archive libspng-0.7.4 https://codeload.github.com/randy408/libspng/tar.gz/refs/tags/v0.7.4
archive miniz-3.1.2 https://codeload.github.com/richgel999/miniz/tar.gz/refs/tags/3.1.2
archive zlib-ng-2.3.3 https://codeload.github.com/zlib-ng/zlib-ng/tar.gz/refs/tags/2.3.3
spng_src="$src/libspng-0.7.4/spng"
for variant in miniz ng; do
    prefix="$work/spng-$variant"
    if [ "$variant" = miniz ]; then
        source=miniz-3.1.2
        options=(-DBUILD_EXAMPLES=OFF -DBUILD_TESTS=OFF)
        includes=(-I"$prefix/include/miniz" -DSPNG_USE_MINIZ)
        library="$prefix/lib/libminiz.a"
    else
        source=zlib-ng-2.3.3
        options=(-DZLIB_COMPAT=ON -DZLIB_ENABLE_TESTS=OFF)
        includes=(-I"$prefix/include")
        library="$prefix/lib/libz.a"
    fi
    build_cmake "$source" "spng-$variant" -DCMAKE_C_COMPILER="$cc" -DCMAKE_C_FLAGS=-O3 \
        -DBUILD_SHARED_LIBS=OFF "${options[@]}"
    "$cc" -O3 -fPIC "${includes[@]}" -c "$spng_src/spng.c" -o "$prefix/spng.o"
    "$cxx" -O3 -std=c++17 -fPIC "${shared[@]}" native/spng.cpp "$prefix/spng.o" \
        -I"$spng_src" "${includes[@]}" '-DBENCH_MINIZ_VERSION="3.1.2"' \
        "$library" -lm -o "$work/bin/spng-$variant.$extension"
done
