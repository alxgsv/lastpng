#!/bin/bash
set -eu
work="$1"
mkdir -p "$work/src" "$work/bin"
src="$work/src"
archive() {
    if [ ! -d "$src/$1" ]; then
        curl -fLsS "$2" -o "$work/spng-source.tgz"
        tar -xzf "$work/spng-source.tgz" -C "$src"
    fi
}
archive libspng-0.7.4 https://codeload.github.com/randy408/libspng/tar.gz/refs/tags/v0.7.4
archive miniz-3.1.2 https://codeload.github.com/richgel999/miniz/tar.gz/refs/tags/3.1.2
archive zlib-ng-2.3.3 https://codeload.github.com/zlib-ng/zlib-ng/tar.gz/refs/tags/2.3.3
training=()
while IFS= read -r path; do
    training+=("$work/spng-training/$path")
done < "$work/spng-training/paths.txt"
spng_src="$src/libspng-0.7.4/spng"
if [ "$(uname -s)" = Darwin ]; then
    cc=clang; cxx=clang++; extension=dylib
    shared=(-dynamiclib)
else
    cc=gcc; cxx=g++; extension=so
    shared=(-shared -Wl,--exclude-libs,ALL)
fi
for variant in miniz ng; do
    build="$work/build-spng-$variant"
    prefix="$work/spng-$variant"
    profile="$work/profile-spng-$variant"
    rm -rf "$profile"
    mkdir -p "$profile"
    for pass in generate use; do
        if [ "$extension" = dylib ]; then
            if [ "$pass" = generate ]; then
                flags="-fprofile-instr-generate"
            else
                flags="-fprofile-instr-use=$profile/merged.profdata"
            fi
        else
            flags="-fprofile-$pass=$profile"
        fi
        if [ "$variant" = miniz ]; then
            levels=04
            source=miniz-3.1.2
            options=(-DBUILD_EXAMPLES=OFF -DBUILD_TESTS=OFF)
            includes=(-I"$prefix/include/miniz" -DSPNG_USE_MINIZ)
            library="$prefix/lib/libminiz.a"
        else
            levels=016
            source=zlib-ng-2.3.3
            options=(-DZLIB_COMPAT=ON -DZLIB_ENABLE_TESTS=OFF)
            includes=(-I"$prefix/include")
            library="$prefix/lib/libz.a"
        fi
        cmake -S "$src/$source" -B "$build" -DCMAKE_BUILD_TYPE=Release -DCMAKE_C_COMPILER="$cc" \
            -DCMAKE_C_FLAGS="-O3 $flags" -DCMAKE_INSTALL_PREFIX="$prefix" -DCMAKE_INSTALL_LIBDIR=lib \
            -DCMAKE_POSITION_INDEPENDENT_CODE=ON -DBUILD_SHARED_LIBS=OFF "${options[@]}"
        cmake --build "$build" --parallel 4
        cmake --install "$build"
        "$cc" -O3 -fPIC $flags "${includes[@]}" -c "$spng_src/spng.c" -o "$prefix/spng.o"
        "$cxx" -O3 -std=c++17 -fPIC $flags "${shared[@]}" native/spng.cpp "$prefix/spng.o" \
            -I"$spng_src" "${includes[@]}" '-DBENCH_MINIZ_VERSION="3.1.2"' \
            "$library" -lm -o "$work/bin/spng-$variant.$extension"
        if [ "$pass" = generate ]; then
            "$cxx" -O3 -std=c++17 $flags build/spng_train.cpp -Inative -I"$spng_src" \
                "$work/bin/spng-$variant.$extension" -Wl,-rpath,"$work/bin" -o "$prefix/train"
            echo "Training spng-$variant PGO on ${#training[@]} images at levels $levels"
            LLVM_PROFILE_FILE="$profile/%m-%p.profraw" "$prefix/train" "$levels" "${training[@]}"
            if [ "$extension" = dylib ]; then
                xcrun llvm-profdata merge "$profile/"*.profraw -o "$profile/merged.profdata"
            fi
        fi
    done
done
