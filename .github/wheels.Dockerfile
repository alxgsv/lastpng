ARG BASE=manylinux
FROM quay.io/pypa/manylinux_2_28:2026.10.03-1 AS manylinux-image
FROM quay.io/pypa/musllinux_1_2:2026.10.03-1 AS musllinux-image

FROM ${BASE}-image AS build
ARG BASE
ENV PATH="/root/.cargo/bin:/opt/python/cp312-cp312/bin:${PATH}"
# musl defaults to a static CRT, which does not support Rust cdylib output.
ENV RUSTFLAGS="-C target-feature=-crt-static"
WORKDIR /src
RUN curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs \
    | sh -s -- -y --profile minimal --default-toolchain stable
COPY dist/*.tar.gz /sdist/
COPY .github/scripts/check-wheel.py .github/scripts/
RUN python -m pip wheel --no-deps --wheel-dir /unrepaired /sdist/*.tar.gz \
    && case "$BASE" in \
        manylinux) platform="manylinux_2_28_$(uname -m)" ;; \
        musllinux) platform="musllinux_1_2_$(uname -m)" ;; \
    esac \
    && auditwheel repair --only-plat --plat "$platform" --wheel-dir /wheels /unrepaired/*.whl \
    && python .github/scripts/check-wheel.py /wheels/*.whl "$platform"

FROM scratch AS wheel
COPY --from=build /wheels/ /
