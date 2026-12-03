#!/bin/bash
source "$(dirname "$0")/common.sh"
if [ "$extension" = dylib ]; then
    prefix="$(brew --prefix jpeg-xl)"
else
    archive libjxl-0.13.0 https://codeload.github.com/libjxl/libjxl/tar.gz/refs/tags/v0.13.0
    archive highway-1.4.0 https://codeload.github.com/google/highway/tar.gz/refs/tags/1.4.0
    archive brotli-1.2.1 https://codeload.github.com/google/brotli/tar.gz/refs/tags/v1.2.1
    rm -rf "$src/libjxl-0.13.0/third_party/highway" "$src/libjxl-0.13.0/third_party/brotli"
    mkdir -p "$src/libjxl-0.13.0/third_party/highway" "$src/libjxl-0.13.0/third_party/brotli"
    cp -a "$src/highway-1.4.0/." "$src/libjxl-0.13.0/third_party/highway/"
    cp -a "$src/brotli-1.2.1/." "$src/libjxl-0.13.0/third_party/brotli/"
    build_cmake libjxl-0.13.0 jxl -DCMAKE_INSTALL_RPATH="$work/jxl/lib" \
        -DBUILD_TESTING=OFF -DJPEGXL_ENABLE_SKCMS=OFF -DJPEGXL_ENABLE_SJPEG=OFF -DJPEGXL_ENABLE_TOOLS=OFF \
        -DJPEGXL_ENABLE_DEVTOOLS=OFF -DJPEGXL_ENABLE_BENCHMARK=OFF -DJPEGXL_ENABLE_EXAMPLES=OFF \
        -DJPEGXL_ENABLE_FUZZERS=OFF -DJPEGXL_ENABLE_DOXYGEN=OFF -DJPEGXL_ENABLE_MANPAGES=OFF \
        -DJPEGXL_ENABLE_JNI=OFF -DJPEGXL_ENABLE_PLUGINS=OFF
    prefix="$work/jxl"
fi
"$cxx" -O3 -std=c++17 -fPIC "${shared[@]}" native/jxl.cpp -I"$prefix/include" -L"$prefix/lib" -ljxl \
    -Wl,-rpath,"$prefix/lib" -o "$work/bin/jxl.$extension"
