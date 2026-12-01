FROM public.ecr.aws/s3j7r9v6/building-ground:22.04-3 AS base
SHELL ["/bin/bash", "-e", "-o", "pipefail", "-c"]
ENV BUILD=/opt/bench/.build
WORKDIR /tmp/src
RUN mkdir -p "$BUILD/bin"

FROM base AS zlib
RUN curl -fsSL https://codeload.github.com/madler/zlib/tar.gz/refs/tags/v1.4 | tar xz && \
    cd zlib-1.4 && CFLAGS="-O3 -fPIC" ./configure --static --prefix="$BUILD/zlib" && make -j4 install
FROM base AS ng
RUN curl -fsSL https://codeload.github.com/zlib-ng/zlib-ng/tar.gz/refs/tags/2.3.3 | tar xz && \
    cmake -S zlib-ng-2.3.3 -B ng -DCMAKE_INSTALL_PREFIX="$BUILD/ng" -DCMAKE_INSTALL_LIBDIR=lib \
        -DCMAKE_BUILD_TYPE=Release -DCMAKE_POSITION_INDEPENDENT_CODE=ON -DBUILD_SHARED_LIBS=OFF \
        -DZLIB_COMPAT=ON -DZLIB_ENABLE_TESTS=OFF && cmake --build ng -j4 && cmake --install ng
FROM base AS png
RUN curl -fsSL https://codeload.github.com/pnggroup/libpng/tar.gz/refs/tags/v1.6.59 | tar xz
COPY --from=zlib /opt/bench/.build/zlib/ /opt/bench/.build/zlib/
COPY --from=ng /opt/bench/.build/ng/ /opt/bench/.build/ng/
RUN for dep in ng zlib; do \
        cmake -S libpng-1.6.59 -B "png-$dep" -DCMAKE_INSTALL_PREFIX="$BUILD/png-$dep" \
            -DCMAKE_INSTALL_LIBDIR=lib -DCMAKE_BUILD_TYPE=Release -DCMAKE_POSITION_INDEPENDENT_CODE=ON \
            -DPNG_SHARED=OFF -DPNG_TESTS=OFF -DPNG_TOOLS=OFF \
            -DZLIB_LIBRARY="$BUILD/$dep/lib/libz.a" -DZLIB_INCLUDE_DIR="$BUILD/$dep/include"; \
        cmake --build "png-$dep" -j4 && cmake --install "png-$dep"; \
    done
COPY native/png.cpp native/image.hpp native/
# Keep the two libpng/zlib pairs private to their respective adapters.
RUN for dep in zlib ng; do \
        libs=(-I"$BUILD/png-$dep/include" -I"$BUILD/$dep/include" "$BUILD/png-$dep/lib/libpng16.a" "$BUILD/$dep/lib/libz.a" -Wl,--exclude-libs,ALL); \
        g++ -O3 -std=c++17 -fPIC -shared native/png.cpp "${libs[@]}" -Wl,-Map,"$BUILD/bin/png-$dep.map" -o "$BUILD/bin/png-$dep.so"; \
    done
FROM base AS spng
COPY native/spng.cpp native/image.hpp native/
COPY build/spng_train.cpp build/build-spng.sh build/
COPY .build/spng-training/ /opt/bench/.build/spng-training/
RUN bash build/build-spng.sh "$BUILD"

FROM base AS zopfli
ENV ZOPFLI_COMMIT=ec2eabdaa8721aeef3028d2c7a82e05373db4eaf
RUN mkdir zopfli-src && \
    curl -fsSL "https://codeload.github.com/google/zopfli/tar.gz/$ZOPFLI_COMMIT" | tar xz --strip-components=1 -C zopfli-src && \
    cmake -S zopfli-src -B zopfli -DCMAKE_BUILD_TYPE=Release -DCMAKE_POSITION_INDEPENDENT_CODE=ON \
        -DCMAKE_POLICY_VERSION_MINIMUM=3.5 \
        -DCMAKE_INSTALL_PREFIX="$BUILD/zopfli" -DCMAKE_INSTALL_LIBDIR=lib -DBUILD_SHARED_LIBS=OFF && \
    cmake --build zopfli -j4 && cmake --install zopfli
COPY native/zopfli.cpp native/image.hpp native/
RUN zopfli_version=$(sed -n 's/^set(PACKAGE_VERSION "\(.*\)")/\1/p' "$BUILD/zopfli/lib/cmake/Zopfli/ZopfliConfigVersion.cmake") && \
    g++ -O3 -std=c++17 -fPIC -shared native/zopfli.cpp -I/tmp/src/zopfli-src/src/zopflipng \
    "-DBENCH_ZOPFLI_VERSION=\"$zopfli_version\"" "-DBENCH_ZOPFLI_COMMIT=\"${ZOPFLI_COMMIT:0:8}\"" \
    "$BUILD/zopfli/lib/libzopflipng.a" "$BUILD/zopfli/lib/libzopfli.a" -Wl,--exclude-libs,ALL -o "$BUILD/bin/zopflipng.so"

FROM base AS imagezero
ENV IMAGEZERO_COMMIT=97427ac739fd8f93772fe54987154d81bdb5d859
RUN mkdir imagezero-src && \
    curl -fsSL "https://codeload.github.com/cfeck/imagezero/tar.gz/$IMAGEZERO_COMMIT" | tar xz --strip-components=1 -C imagezero-src
COPY native/imagezero.cpp native/image.hpp native/
RUN imagezero_version=$(sed -n 's/^AC_INIT(\[libiz\],\[\([^]]*\)\]).*/\1/p' imagezero-src/configure.in) && \
    g++ -O3 -std=c++17 -fPIC -shared native/imagezero.cpp imagezero-src/libiz.cpp imagezero-src/table.cpp \
    -Iimagezero-src \
    "-DBENCH_IMAGEZERO_VERSION=\"$imagezero_version\"" "-DBENCH_IMAGEZERO_COMMIT=\"${IMAGEZERO_COMMIT:0:8}\"" \
    -o "$BUILD/bin/imagezero.so"

FROM base AS fnbli
ENV NBLI_COMMIT=6561fc841fe44e0de23544ba0c57dd9ef611cfce
RUN mkdir nbli-src && \
    curl -fsSL "https://codeload.github.com/WangXuan95/NBLI/tar.gz/$NBLI_COMMIT" | tar xz --strip-components=1 -C nbli-src
COPY native/fnbli.cpp native/image.hpp native/
RUN g++ -O3 -std=c++17 -fPIC -mavx2 -c nbli-src/src/fNBLI/fNBLI.cpp -o fnbli.o && \
    g++ -O3 -std=c++17 -fPIC -shared native/fnbli.cpp fnbli.o -Inbli-src/src/fNBLI \
    "-DBENCH_NBLI_COMMIT=\"${NBLI_COMMIT:0:8}\"" -o "$BUILD/bin/fnbli.so"

FROM base AS jxl
RUN apt-get update && apt-get install -y --no-install-recommends liblcms2-dev && rm -rf /var/lib/apt/lists/*
RUN curl -fsSL https://codeload.github.com/libjxl/libjxl/tar.gz/refs/tags/v0.13.0 | tar xz && \
    curl -fsSL https://codeload.github.com/google/highway/tar.gz/refs/tags/1.3.0 | tar xz && \
    curl -fsSL https://codeload.github.com/google/brotli/tar.gz/refs/tags/v1.2.0 | tar xz && \
    cp -a highway-1.3.0/. libjxl-0.13.0/third_party/highway/ && \
    cp -a brotli-1.2.0/. libjxl-0.13.0/third_party/brotli/ && \
    cmake -S libjxl-0.13.0 -B jxl-build -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_INSTALL_PREFIX="$BUILD/jxl" -DCMAKE_INSTALL_LIBDIR=lib -DCMAKE_INSTALL_RPATH="$BUILD/jxl/lib" \
        -DBUILD_TESTING=OFF -DJPEGXL_ENABLE_SKCMS=OFF -DJPEGXL_ENABLE_SJPEG=OFF -DJPEGXL_ENABLE_TOOLS=OFF \
        -DJPEGXL_ENABLE_DEVTOOLS=OFF -DJPEGXL_ENABLE_BENCHMARK=OFF -DJPEGXL_ENABLE_EXAMPLES=OFF \
        -DJPEGXL_ENABLE_FUZZERS=OFF -DJPEGXL_ENABLE_DOXYGEN=OFF -DJPEGXL_ENABLE_MANPAGES=OFF \
        -DJPEGXL_ENABLE_JNI=OFF -DJPEGXL_ENABLE_PLUGINS=OFF && \
    cmake --build jxl-build -j4 && cmake --install jxl-build

FROM base AS bench
WORKDIR /opt/bench
RUN apt-get update && apt-get install -y --no-install-recommends libwebp-dev libaom-dev liblcms2-2 && rm -rf /var/lib/apt/lists/*
RUN curl -fsSL https://codeload.github.com/AOMediaCodec/libavif/tar.gz/refs/tags/v1.4.2 | tar xz && \
    cmake -S libavif-1.4.2 -B avif-build -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_INSTALL_PREFIX="$BUILD/avif" -DCMAKE_INSTALL_LIBDIR=lib \
        -DAVIF_CODEC_AOM=SYSTEM -DAVIF_LIBYUV=OFF -DAVIF_BUILD_APPS=OFF && \
    cmake --build avif-build -j4 && cmake --install avif-build
COPY native/webp.cpp native/image.hpp native/
RUN g++ -O3 -std=c++17 -fPIC -shared native/webp.cpp -lwebp -o "$BUILD/bin/webp.so"
COPY native/avif.cpp native/
RUN g++ -O3 -std=c++17 -fPIC -shared native/avif.cpp -I"$BUILD/avif/include" -L"$BUILD/avif/lib" -lavif \
    -Wl,-rpath,"$BUILD/avif/lib" -o "$BUILD/bin/avif-aom.so"
COPY --from=jxl /opt/bench/.build/jxl/ .build/jxl/
COPY native/jxl.cpp native/qoi.cpp native/
RUN g++ -O3 -std=c++17 -fPIC -shared native/jxl.cpp -I"$BUILD/jxl/include" -L"$BUILD/jxl/lib" -ljxl \
    -Wl,-rpath,"$BUILD/jxl/lib" -o "$BUILD/bin/jxl.so"
ENV QOI_COMMIT=ffb2d2cb74a1de60819b21b939f7209aa53e91c1
RUN curl -fsSL "https://codeload.github.com/phoboslab/qoi/tar.gz/$QOI_COMMIT" | tar xz && \
    g++ -O3 -std=c++17 -fPIC -shared native/qoi.cpp -I"qoi-$QOI_COMMIT" \
    "-DBENCH_QOI_COMMIT=\"$QOI_COMMIT\"" -o "$BUILD/bin/qoi.so"
RUN python3 -m pip install --no-cache-dir uv==0.13.3
COPY pyproject.toml uv.lock ./
ENV UV_LINK_MODE=copy
RUN uv sync --locked --python /usr/bin/python3
COPY --from=png /opt/bench/.build/bin/ .build/bin/
COPY --from=spng /opt/bench/.build/bin/ .build/bin/
COPY --from=zopfli /opt/bench/.build/bin/ .build/bin/
COPY --from=imagezero /opt/bench/.build/bin/ .build/bin/
COPY --from=fnbli /opt/bench/.build/bin/ .build/bin/

ENV LASTPNG_BENCH_BIN=/opt/bench/.build/bin \
    UV_PROJECT_ENVIRONMENT=/opt/bench/.venv \
    CARGO_TARGET_DIR=/opt/bench/target \
    PATH="/opt/bench/.venv/bin:${PATH}"
WORKDIR /work/bench
