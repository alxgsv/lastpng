#!/bin/bash
source "$(dirname "$0")/common.sh"
test "$(uname -sm)" = "Linux x86_64"
commit=6561fc841fe44e0de23544ba0c57dd9ef611cfce
archive "NBLI-$commit" "https://codeload.github.com/WangXuan95/NBLI/tar.gz/$commit"
source_dir="$src/NBLI-$commit/src/fNBLI"
"$cxx" -O3 -std=c++17 -fPIC -mavx2 -c "$source_dir/fNBLI.cpp" -o "$work/fnbli.o"
"$cxx" -O3 -std=c++17 -fPIC "${shared[@]}" native/fnbli.cpp "$work/fnbli.o" -I"$source_dir" \
    "-DBENCH_NBLI_COMMIT=\"${commit:0:8}\"" -o "$work/bin/fnbli.$extension"
