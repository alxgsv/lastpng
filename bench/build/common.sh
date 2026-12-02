set -eu
cd "$(dirname "${BASH_SOURCE[0]}")/.."
work="${1:-$PWD/.build}"
mkdir -p "$work"
work="$(cd "$work" && pwd)"
mkdir -p "$work/src" "$work/bin"
src="$work/src"
if [ "$(uname -s)" = Darwin ]; then
    jobs="$(sysctl -n hw.ncpu)"
    cc=clang; cxx=clang++; extension=dylib
    shared=(-dynamiclib)
else
    jobs="$(nproc)"
    cc=gcc; cxx=g++; extension=so
    shared=(-shared -Wl,--exclude-libs,ALL)
fi
archive() {
    if [ ! -d "$src/$1" ]; then
        curl -fLsS "$2" -o "$work/source.tgz"
        tar -xzf "$work/source.tgz" -C "$src"
    fi
}
build_cmake() {
    cmake -S "$src/$1" -B "$work/build-$2" -DCMAKE_INSTALL_PREFIX="$work/$2" \
        -DCMAKE_INSTALL_LIBDIR=lib -DCMAKE_INSTALL_NAME_DIR="$work/$2/lib" \
        -DCMAKE_BUILD_TYPE=Release -DCMAKE_POSITION_INDEPENDENT_CODE=ON "${@:3}"
    cmake --build "$work/build-$2" --parallel "$jobs"
    cmake --install "$work/build-$2"
}
