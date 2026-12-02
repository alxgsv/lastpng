#!/bin/bash
source "$(dirname "$0")/common.sh"
commit=ec2eabdaa8721aeef3028d2c7a82e05373db4eaf
archive "zopfli-$commit" "https://codeload.github.com/google/zopfli/tar.gz/$commit"
build_cmake "zopfli-$commit" zopfli -DCMAKE_POLICY_VERSION_MINIMUM=3.5 -DBUILD_SHARED_LIBS=OFF
prefix="$work/zopfli"
version=$(sed -n 's/^set(PACKAGE_VERSION "\(.*\)")/\1/p' "$prefix/lib/cmake/Zopfli/ZopfliConfigVersion.cmake")
"$cxx" -O3 -std=c++17 -fPIC "${shared[@]}" native/zopfli.cpp -I"$src/zopfli-$commit/src/zopflipng" \
    "-DBENCH_ZOPFLI_VERSION=\"$version\"" "-DBENCH_ZOPFLI_COMMIT=\"${commit:0:8}\"" \
    "$prefix/lib/libzopflipng.a" "$prefix/lib/libzopfli.a" -o "$work/bin/zopflipng.$extension"
