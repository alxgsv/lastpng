#!/bin/bash
source "$(dirname "$0")/common.sh"
commit=97427ac739fd8f93772fe54987154d81bdb5d859
archive "imagezero-$commit" "https://codeload.github.com/cfeck/imagezero/tar.gz/$commit"
source_dir="$src/imagezero-$commit"
version=$(sed -n 's/^AC_INIT(\[libiz\],\[\([^]]*\)\]).*/\1/p' "$source_dir/configure.in")
"$cxx" -O3 -std=c++17 -fPIC "${shared[@]}" native/imagezero.cpp "$source_dir/libiz.cpp" "$source_dir/table.cpp" \
    -I"$source_dir" "-DBENCH_IMAGEZERO_VERSION=\"$version\"" "-DBENCH_IMAGEZERO_COMMIT=\"${commit:0:8}\"" \
    -o "$work/bin/imagezero.$extension"
