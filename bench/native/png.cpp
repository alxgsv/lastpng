#include "png_read.hpp"

static void write_bytes(png_structp png, png_bytep src, size_t n) {
    auto& out = *static_cast<Bytes*>(png_get_io_ptr(png));
    out.insert(out.end(), src, src + n);
}

extern "C" long long encode_native(const char* preset, const char* path, const char* dest) try {
    const auto source = load(path);
    auto im = decode(source, false, true);
    int level = std::stoi(preset);
    auto start = Clock::now();
    Bytes output;
    auto png = png_create_write_struct(PNG_LIBPNG_VER_STRING, nullptr, nullptr, nullptr);
    auto info = png_create_info_struct(png);
    png_set_write_fn(png, &output, write_bytes, nullptr);
    png_set_IHDR(png, info, im.width, im.height, im.depth, im.type, PNG_INTERLACE_NONE, 0, 0);
    if (!im.palette.empty()) png_set_PLTE(png, info, im.palette.data(), im.palette.size());
    if (!im.alpha.empty()) png_set_tRNS(png, info, im.alpha.data(), im.alpha.size(), nullptr);
    if (im.has_key) png_set_tRNS(png, info, nullptr, 0, &im.key);
    png_set_compression_level(png, level);
    png_set_filter(png, 0, PNG_ALL_FILTERS);
    png_write_info(png, info);
    png_write_image(png, im.rows.data());
    png_write_end(png, info);
    auto ns = elapsed(start);
    png_destroy_write_struct(&png, &info);
    std::ofstream file(dest, std::ios::binary);
    file.write(reinterpret_cast<const char*>(output.data()), output.size());
    file.close();
    return file ? ns : -1;
} catch (const std::exception&) {
    return -1;
}
