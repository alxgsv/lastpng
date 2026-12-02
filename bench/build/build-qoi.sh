#!/bin/bash
source "$(dirname "$0")/common.sh"
commit=ffb2d2cb74a1de60819b21b939f7209aa53e91c1
archive "qoi-$commit" "https://codeload.github.com/phoboslab/qoi/tar.gz/$commit"
"$cxx" -O3 -std=c++17 -fPIC "${shared[@]}" native/qoi.cpp -I"$src/qoi-$commit" \
    "-DBENCH_QOI_COMMIT=\"$commit\"" -o "$work/bin/qoi.$extension"
