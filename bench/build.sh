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
archive optipng-7.9.1 https://downloads.sourceforge.net/project/optipng/OptiPNG/optipng-7.9.1/optipng-7.9.1.tar.gz
build_cmake() {
    cmake -S "$src/$1" -B "$work/build-$2" -DCMAKE_INSTALL_PREFIX="$work/$2" \
        -DCMAKE_INSTALL_NAME_DIR="$work/$2/lib" -DCMAKE_BUILD_TYPE=Release "${@:3}"
    cmake --build "$work/build-$2" --parallel 4
    cmake --install "$work/build-$2"
}
build_cmake zlib-ng-2.3.3 ng -DZLIB_COMPAT=ON -DZLIB_ENABLE_TESTS=OFF -DBUILD_SHARED_LIBS=ON
for variant in zlib ng; do
    dep="$work/ng"
    if [ "$variant" = zlib ]; then dep="$(brew --prefix zlib)"; fi
    build_cmake libpng-1.6.59 "png-$variant" -DPNG_TESTS=OFF -DPNG_TOOLS=OFF -DPNG_STATIC=OFF \
        -DZLIB_LIBRARY="$dep/lib/libz.dylib" -DZLIB_INCLUDE_DIR="$dep/include"
done
prefix="$work/png-zlib"
verify="$work/bin/libbenchverify.dylib"
clang++ -std=c++17 -O3 -dynamiclib native/verify.cpp -I"$prefix/include" \
    "$prefix/lib/libpng16.dylib" -install_name "$verify" -o "$verify"
for variant in zlib ng; do
    prefix="$work/png-$variant"
    clang++ -std=c++17 -O3 -dynamiclib native/png.cpp -I"$prefix/include" "$prefix/lib/libpng16.dylib" -o "$work/bin/png-$variant.dylib"
done
opt="$src/optipng-7.9.1"
if [ ! -f "$opt/src/optipng/Makefile" ]; then
    (cd "$opt" && CC=clang CPPFLAGS="-I$(brew --prefix libpng)/include" LDFLAGS="-L$(brew --prefix libpng)/lib" ./configure --with-system-libpng --with-system-zlib)
fi
make -C "$opt" -j4
for slot in 1 2 3 4; do
    clang -O2 -dynamiclib -Wl,-exported_symbol,_encode_native -I"$opt/src/optipng" native/opt.c "$opt/src/optipng/"{optim,bitset,ioutil,ratio}.o \
    "$opt/src/pngxtern/libpngxtern.a" "$opt/src/opngreduc/libopngreduc.a" \
    "$opt/third_party/"{gifread/libgifread,minitiff/libminitiff,pnmio/libpnmio}.a \
    "$(brew --prefix libpng)/lib/libpng16.dylib" -lz -o "$work/bin/optipng-$slot.dylib"
done
prefix="$(brew --prefix zopfli)"
clang++ -O3 -std=c++17 -dynamiclib native/zopfli.cpp -I"$prefix/include" "$prefix/lib/libzopflipng.dylib" -o "$work/bin/zopflipng.dylib"
cargo build --release --locked
