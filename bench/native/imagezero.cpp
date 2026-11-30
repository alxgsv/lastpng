#include "png_read.hpp"
#include <libiz.h>
#include <memory>

// Initialize shared tables before any worker enters the codec.
__attribute__((constructor)) static void initialize_tables() {
    IZ::initDecodeTable();
}

extern "C" const char* encoder_version(const char*) {
    return BENCH_IMAGEZERO_VERSION " git " BENCH_IMAGEZERO_COMMIT;
}

static bool read_rgb(const char* path, Bytes& pixels, unsigned& width, unsigned& height) {
    auto image = decode(load(path), true, true, true);
    if (image.type != PNG_COLOR_TYPE_RGB && image.type != PNG_COLOR_TYPE_RGB_ALPHA) return false;
    width = image.width;
    height = image.height;
    if (width > 16384 || height > 16384) return false;
    const size_t sample = image.depth / 8;
    size_t dest = 0;
    for (size_t offset = 0; offset < image.data.size(); offset += 4 * sample) {
        const auto* pixel = image.data.data() + offset;
        if (pixel[3 * sample] != 255 || (sample == 2 && pixel[7] != 255)) return false;
        for (size_t channel = 0; channel < 3; ++channel) {
            if (sample == 2 && pixel[2 * channel] != pixel[2 * channel + 1]) return false;
            image.data[dest++] = pixel[channel * sample];
        }
    }
    image.data.resize(dest);
    pixels = std::move(image.data);
    return true;
}

extern "C" long long encode_native(const char*, const char* path,
    const unsigned char** data, size_t* size, void** owner) try {
    Bytes pixels;
    unsigned width, height;
    if (!read_rgb(path, pixels, width, height)) return -2;
    IZ::Image<> image;
    image.setWidth(width);
    image.setHeight(height);
    image.setSamplesPerLine(width * 3);
    image.setData(pixels.data());
    auto start = Clock::now();
    // The upstream CLI uses this bound, including padding for the bit coder.
    auto output = std::unique_ptr<unsigned char[]>(new unsigned char[size_t(width) * height * 4 + 33]);
    auto end = IZ::encodeImage(image, output.get());
    auto ns = elapsed(start);
    *size = end - output.get();
    *data = output.get();
    *owner = output.release();
    return ns;
} catch (const std::exception&) {
    return -1;
}

extern "C" long long verify_native(const char* path, const unsigned char* data, size_t size) try {
    if (size < 4) return -1;
    Bytes expected;
    unsigned width, height;
    if (!read_rgb(path, expected, width, height)) return -1;
    IZ::Image<> image;
    IZ::decodeImageSize(image, data);
    if (image.width() != int(width) || image.height() != int(height)) return -1;
    Bytes actual(expected.size());
    image.setData(actual.data());
    IZ::decodeImage(image, data);
    return actual == expected ? 0 : -1;
} catch (const std::exception&) {
    return -1;
}

extern "C" void free_native(void* owner) {
    delete[] static_cast<unsigned char*>(owner);
}
