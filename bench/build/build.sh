#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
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
imagezero_commit=97427ac739fd8f93772fe54987154d81bdb5d859
archive "imagezero-$imagezero_commit" "https://codeload.github.com/cfeck/imagezero/tar.gz/$imagezero_commit"
qoi_commit=ffb2d2cb74a1de60819b21b939f7209aa53e91c1
archive "qoi-$qoi_commit" "https://codeload.github.com/phoboslab/qoi/tar.gz/$qoi_commit"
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
for variant in zlib ng; do
    prefix="$work/png-$variant"
    dep="$work/ng"
    if [ "$variant" = zlib ]; then dep="$zlib_prefix"; fi
    clang++ -std=c++17 -O3 -dynamiclib native/png.cpp -I"$prefix/include" -I"$dep/include" \
        "$prefix/lib/libpng16.dylib" "$dep/lib/libz.dylib" -o "$work/bin/png-$variant.dylib"
done
python3 build/prepare-spng-training.py "$work/spng-training"
bash build/build-spng.sh "$work"
build_cmake "zopfli-$zopfli_commit" zopfli -DCMAKE_POLICY_VERSION_MINIMUM=3.5 \
    -DCMAKE_POSITION_INDEPENDENT_CODE=ON -DBUILD_SHARED_LIBS=OFF
prefix="$work/zopfli"
zopfli_version=$(sed -n 's/^set(PACKAGE_VERSION "\(.*\)")/\1/p' "$prefix/lib/cmake/Zopfli/ZopfliConfigVersion.cmake")
clang++ -O3 -std=c++17 -dynamiclib native/zopfli.cpp -I"$prefix/include" \
    "-DBENCH_ZOPFLI_VERSION=\"$zopfli_version\"" "-DBENCH_ZOPFLI_COMMIT=\"${zopfli_commit:0:8}\"" \
    "$prefix/lib/libzopflipng.a" "$prefix/lib/libzopfli.a" -o "$work/bin/zopflipng.dylib"
imagezero_src="$src/imagezero-$imagezero_commit"
imagezero_version=$(sed -n 's/^AC_INIT(\[libiz\],\[\([^]]*\)\]).*/\1/p' "$imagezero_src/configure.in")
clang++ -O3 -std=c++17 -dynamiclib native/imagezero.cpp "$imagezero_src/libiz.cpp" "$imagezero_src/table.cpp" \
    -I"$imagezero_src" \
    "-DBENCH_IMAGEZERO_VERSION=\"$imagezero_version\"" "-DBENCH_IMAGEZERO_COMMIT=\"${imagezero_commit:0:8}\"" \
    -o "$work/bin/imagezero.dylib"
webp_prefix="$(brew --prefix webp)"
clang++ -O3 -std=c++17 -dynamiclib native/webp.cpp -I"$webp_prefix/include" \
    "$webp_prefix/lib/libwebp.dylib" -o "$work/bin/webp.dylib"
avif_prefix="$(brew --prefix libavif)"
clang++ -O3 -std=c++17 -dynamiclib native/avif.cpp -I"$avif_prefix/include" \
    "$avif_prefix/lib/libavif.dylib" -o "$work/bin/avif-aom.dylib"
jxl_prefix="$(brew --prefix jpeg-xl)"
clang++ -O3 -std=c++17 -dynamiclib native/jxl.cpp -I"$jxl_prefix/include" \
    "$jxl_prefix/lib/libjxl.dylib" -o "$work/bin/jxl.dylib"
clang++ -O3 -std=c++17 -dynamiclib native/qoi.cpp -I"$src/qoi-$qoi_commit" \
    "-DBENCH_QOI_COMMIT=\"$qoi_commit\"" -o "$work/bin/qoi.dylib"
cargo build --release --locked
