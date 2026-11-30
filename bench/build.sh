#!/bin/bash
set -eu
cd "$(dirname "$0")"
test "$(uname -sm)" = "Darwin arm64"
work="$PWD/.build"
mkdir -p "$work/src" "$work/bin"
src="$work/src"
archive() {
    if [ ! -d "$src/$1" ]; then
        curl -fLsS "$2" -o "$work/source.tgz"
        tar -xzf "$work/source.tgz" -C "$src"
    fi
}
archive libpng-1.6.59 https://codeload.github.com/pnggroup/libpng/tar.gz/refs/tags/v1.6.59
archive zlib-ng-2.3.3 https://codeload.github.com/zlib-ng/zlib-ng/tar.gz/refs/tags/2.3.3
zopfli_commit=ec2eabdaa8721aeef3028d2c7a82e05373db4eaf
archive "zopfli-$zopfli_commit" "https://codeload.github.com/google/zopfli/tar.gz/$zopfli_commit"
build_cmake() {
    cmake -S "$src/$1" -B "$work/build-$2" -DCMAKE_INSTALL_PREFIX="$work/$2" \
        -DCMAKE_INSTALL_NAME_DIR="$work/$2/lib" -DCMAKE_BUILD_TYPE=Release "${@:3}"
    cmake --build "$work/build-$2" --parallel 4
    cmake --install "$work/build-$2"
}
build_cmake zlib-ng-2.3.3 ng -DZLIB_COMPAT=ON -DZLIB_ENABLE_TESTS=OFF -DBUILD_SHARED_LIBS=ON
zlib_prefix="$(brew --prefix zlib)"
for variant in zlib ng; do
    dep="$work/ng"
    if [ "$variant" = zlib ]; then dep="$zlib_prefix"; fi
    build_cmake libpng-1.6.59 "png-$variant" -DPNG_TESTS=OFF -DPNG_TOOLS=OFF -DPNG_STATIC=OFF \
        -DZLIB_LIBRARY="$dep/lib/libz.dylib" -DZLIB_INCLUDE_DIR="$dep/include"
done
prefix="$work/png-zlib"
verify="$work/bin/libbenchverify.dylib"
clang++ -std=c++17 -O3 -dynamiclib native/verify.cpp -I"$prefix/include" \
    "$prefix/lib/libpng16.dylib" -install_name "$verify" -o "$verify"
for variant in zlib ng; do
    prefix="$work/png-$variant"
    dep="$work/ng"
    if [ "$variant" = zlib ]; then dep="$zlib_prefix"; fi
    clang++ -std=c++17 -O3 -dynamiclib native/png.cpp -I"$prefix/include" -I"$dep/include" \
        "$prefix/lib/libpng16.dylib" "$dep/lib/libz.dylib" -o "$work/bin/png-$variant.dylib"
done
build_cmake "zopfli-$zopfli_commit" zopfli -DCMAKE_POLICY_VERSION_MINIMUM=3.5 \
    -DCMAKE_POSITION_INDEPENDENT_CODE=ON -DBUILD_SHARED_LIBS=OFF
prefix="$work/zopfli"
zopfli_version=$(sed -n 's/^set(PACKAGE_VERSION "\(.*\)")/\1/p' "$prefix/lib/cmake/Zopfli/ZopfliConfigVersion.cmake")
clang++ -O3 -std=c++17 -dynamiclib native/zopfli.cpp -I"$prefix/include" \
    "-DBENCH_ZOPFLI_VERSION=\"$zopfli_version\"" "-DBENCH_ZOPFLI_COMMIT=\"${zopfli_commit:0:8}\"" \
    "$prefix/lib/libzopflipng.a" "$prefix/lib/libzopfli.a" -o "$work/bin/zopflipng.dylib"
cargo build --release --locked
