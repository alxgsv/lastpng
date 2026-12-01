#include "image.hpp"
#include <spng.h>
#include <cstdlib>
#include <memory>
#include <string>
#ifndef SPNG_USE_MINIZ
#include <zlib.h>
#endif

extern "C" const char* encoder_version(const char*) {
    static const std::string version = std::string(spng_version_string()) +
#ifdef SPNG_USE_MINIZ
        " + miniz " BENCH_MINIZ_VERSION " PGO";
#else
        " + zlib-ng " ZLIBNG_VERSION " PGO";
#endif
    return version.c_str();
}

extern "C" long long encode_native(const char* preset, const ImageView* image,
    const unsigned char** data, size_t* size, void** owner) try {
    const auto& im = *image;
    spng_ihdr header{im.width, im.height, static_cast<uint8_t>(im.depth), static_cast<uint8_t>(im.color), 0, 0, 0};
    spng_plte palette{};
    palette.n_entries = im.palette.size / 3;
    for (unsigned i = 0; i < palette.n_entries; ++i)
        palette.entries[i] = {im.palette.data[i * 3], im.palette.data[i * 3 + 1], im.palette.data[i * 3 + 2], 0};
    spng_trns transparency{};
    if (im.transparency.size) {
        if (im.color == Palette) {
            transparency.n_type3_entries = im.transparency.size;
            std::memcpy(transparency.type3_alpha, im.transparency.data, im.transparency.size);
        } else {
            auto value = [&](unsigned index) {
                return (im.transparency.data[index] << 8) | im.transparency.data[index + 1];
            };
            if (im.color == Gray) transparency.gray = value(0);
            else { transparency.red = value(0); transparency.green = value(2); transparency.blue = value(4); }
        }
    }
    int level = std::stoi(preset);
    auto start = Clock::now();
    std::unique_ptr<spng_ctx, decltype(&spng_ctx_free)> ctx(spng_ctx_new(SPNG_CTX_ENCODER), spng_ctx_free);
    if (!ctx || spng_set_option(ctx.get(), SPNG_ENCODE_TO_BUFFER, 1) ||
        spng_set_option(ctx.get(), SPNG_IMG_COMPRESSION_LEVEL, level) ||
        spng_set_ihdr(ctx.get(), &header) ||
        (im.palette.size && spng_set_plte(ctx.get(), &palette)) ||
        (im.transparency.size && spng_set_trns(ctx.get(), &transparency)) ||
        spng_encode_image(ctx.get(), im.pixels.data, im.pixels.size, SPNG_FMT_RAW, SPNG_ENCODE_FINALIZE))
        return -1;
    int error = 0;
    void* buffer = spng_get_png_buffer(ctx.get(), size, &error);
    if (error) return -1;
    auto ns = elapsed(start);
    *data = static_cast<unsigned char*>(buffer);
    *owner = buffer;
    return ns;
} catch (const std::exception&) {
    return -1;
}

extern "C" void free_native(void* owner) {
    std::free(owner);
}
