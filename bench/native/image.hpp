#pragma once
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <stdexcept>
#include <vector>

using Bytes = std::vector<unsigned char>;
using Clock = std::chrono::steady_clock;

struct BufferView {
    const unsigned char* data;
    size_t size;
};

// Borrows buffers owned by the Rust source or reference handle.
struct ImageView {
    uint32_t width, height, depth, color;
    BufferView pixels, palette, transparency, encoded;
};

enum ColorType { Gray = 0, RGB = 2, Palette = 3, GrayAlpha = 4, RGBA = 6 };

static long long elapsed(Clock::time_point start) {
    return std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now() - start).count();
}
