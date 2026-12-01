#include "image.hpp"
#include <spng.h>
#include <fstream>
#include <iterator>
#include <memory>
#include <string>

extern "C" long long encode_native(const char*, const ImageView*, const unsigned char**, size_t*, void**);
extern "C" void free_native(void*);

int main(int argc, char** argv) try {
    if (argc < 3) return 1;
    const std::string levels = argv[1];
    for (int arg = 2; arg < argc; ++arg) {
        std::ifstream file(argv[arg], std::ios::binary);
        Bytes png{std::istreambuf_iterator<char>(file), std::istreambuf_iterator<char>()};
        std::unique_ptr<spng_ctx, decltype(&spng_ctx_free)> ctx(spng_ctx_new(0), spng_ctx_free);
        spng_ihdr header{};
        size_t length = 0;
        if (!ctx || spng_set_png_buffer(ctx.get(), png.data(), png.size()) ||
            spng_get_ihdr(ctx.get(), &header) || spng_decoded_image_size(ctx.get(), SPNG_FMT_RAW, &length))
            return 1;
        Bytes pixels(length), palette, transparency;
        spng_plte plte{};
        int error = spng_get_plte(ctx.get(), &plte);
        if (error && error != SPNG_ECHUNKAVAIL) return 1;
        if (!error)
            for (unsigned i = 0; i < plte.n_entries; ++i)
                palette.insert(palette.end(), {plte.entries[i].red, plte.entries[i].green, plte.entries[i].blue});
        spng_trns trns{};
        error = spng_get_trns(ctx.get(), &trns);
        if (error && error != SPNG_ECHUNKAVAIL) return 1;
        if (!error) {
            auto append = [&](uint16_t value) {
                transparency.push_back(value >> 8);
                transparency.push_back(value & 255);
            };
            if (header.color_type == Palette)
                transparency.assign(trns.type3_alpha, trns.type3_alpha + trns.n_type3_entries);
            else if (header.color_type == Gray) append(trns.gray);
            else { append(trns.red); append(trns.green); append(trns.blue); }
        }
        if (spng_decode_image(ctx.get(), pixels.data(), pixels.size(), SPNG_FMT_RAW, 0)) return 1;
        ImageView image{header.width, header.height, header.bit_depth, header.color_type,
                        {pixels.data(), pixels.size()}, {palette.data(), palette.size()},
                        {transparency.data(), transparency.size()}, {nullptr, 0}};
        for (char level : levels) {
            const unsigned char* output = nullptr;
            void* owner = nullptr;
            size_t size = 0;
            const char preset[] = {level, 0};
            if (encode_native(preset, &image, &output, &size, &owner) < 0) return 1;
            free_native(owner);
        }
    }
    return 0;
} catch (const std::exception&) {
    return 1;
}
