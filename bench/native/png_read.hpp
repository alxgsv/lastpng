#pragma once
#include <png.h>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <vector>

using Bytes = std::vector<unsigned char>;
using Clock = std::chrono::steady_clock;
struct Input { const unsigned char* bytes; size_t size, offset = 0; };

static Bytes load(const char* path) {
    std::ifstream file(path, std::ios::binary | std::ios::ate);
    if (!file) throw std::runtime_error(path);
    const std::streamoff length = file.tellg();
    if (length < 0) throw std::runtime_error(path);
    Bytes bytes(static_cast<size_t>(length));
    if (!file.seekg(0).read(reinterpret_cast<char*>(bytes.data()), length))
        throw std::runtime_error(path);
    return bytes;
}
static void read_bytes(png_structp png, png_bytep dst, size_t n) {
    auto& input = *static_cast<Input*>(png_get_io_ptr(png));
    if (n > input.size - input.offset) png_error(png, "short input");
    std::memcpy(dst, input.bytes + input.offset, n);
    input.offset += n;
}
struct Image {
    unsigned width, height;
    int depth, type;
    Bytes data, alpha;
    std::vector<png_color> palette;
    png_color_16 key{};
    bool has_key = false;
    std::vector<png_bytep> rows;
};
static Image decode(Input input, bool rgba16, bool corpus_input, bool compact = false) {
    auto fail = [](png_structp, png_const_charp message) { throw std::runtime_error(message); };
    auto warn = [](png_structp, png_const_charp message) {
        if (std::strncmp(message, "iCCP:", 5) != 0)
            std::fprintf(stderr, "libpng warning: %s\n", message);
    };
    auto png = png_create_read_struct(PNG_LIBPNG_VER_STRING, nullptr, fail, warn);
    if (!png) throw std::bad_alloc();
    auto info = png_create_info_struct(png);
    struct Cleanup {
        png_structp& png;
        png_infop& info;
        ~Cleanup() { png_destroy_read_struct(&png, &info, nullptr); }
    } cleanup{png, info};
    if (!info) throw std::bad_alloc();
    // Some source PNGs understate the DEFLATE window in their zlib header.
    if (corpus_input)
        png_set_option(png, PNG_MAXIMUM_INFLATE_WINDOW, PNG_OPTION_ON);
    png_set_read_fn(png, &input, read_bytes);
    png_read_info(png, info);
    Image im{};
    im.width = png_get_image_width(png, info);
    im.height = png_get_image_height(png, info);
    im.type = png_get_color_type(png, info);
    im.depth = png_get_bit_depth(png, info);
    png_colorp palette;
    int count;
    if (png_get_PLTE(png, info, &palette, &count)) im.palette.assign(palette, palette + count);
    png_bytep alpha;
    png_color_16p key;
    bool trns = png_get_tRNS(png, info, &alpha, &count, &key);
    if (trns && im.type == PNG_COLOR_TYPE_PALETTE) im.alpha.assign(alpha, alpha + count);
    else if (trns) { im.key = *key; im.has_key = true; }
    if (rgba16) {
        if (compact) png_set_expand(png);
        else png_set_expand_16(png);
        png_set_gray_to_rgb(png);
        if (!trns && !(im.type & PNG_COLOR_MASK_ALPHA))
            png_set_add_alpha(png, compact && im.depth != 16 ? 255 : 65535, PNG_FILLER_AFTER);
    }
    png_set_interlace_handling(png);
    png_read_update_info(png, info);
    auto stride = png_get_rowbytes(png, info);
    if (rgba16) {
        im.depth = png_get_bit_depth(png, info);
        if (stride != size_t(im.width) * 4 * (im.depth / 8))
            throw std::runtime_error("unexpected RGBA stride");
    }
    im.data.resize(stride * im.height);
    for (unsigned y = 0; y < im.height; ++y) im.rows.push_back(im.data.data() + y * stride);
    png_read_image(png, im.rows.data());
    png_read_end(png, nullptr);
    return im;
}
static Image decode(const Bytes& bytes, bool rgba16, bool corpus_input, bool compact = false) {
    return decode({bytes.data(), bytes.size()}, rgba16, corpus_input, compact);
}
static long long elapsed(Clock::time_point start) {
    return std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now() - start).count();
}
