#include "png_read.hpp"
#include "verify.h"

static long long compare(const Image& expected, const unsigned char* output, size_t size) {
    auto start = Clock::now();
    auto actual = decode({output, size}, true, false, true);
    auto ns = elapsed(start);
    if (expected.width != actual.width || expected.height != actual.height) return -1;
    if (actual.depth == expected.depth) {
        if (actual.data == expected.data) return ns;
        size_t sample = actual.depth / 8;
        for (size_t i = 0; i < actual.data.size(); i += 4 * sample) {
            const unsigned char *a = actual.data.data() + i, *e = expected.data.data() + i;
            if (std::memcmp(a + 3 * sample, e + 3 * sample, sample) ||
                ((e[3 * sample] || (sample == 2 && e[7])) && std::memcmp(a, e, 3 * sample)))
                return -1;
        }
        return ns;
    }
    // Compare mixed depths exactly, including the low byte of 16-bit samples.
    const Image& wide = actual.depth == 16 ? actual : expected;
    const Image& narrow = actual.depth == 8 ? actual : expected;
    for (size_t i = 0; i < narrow.data.size(); i += 4) {
        const unsigned char *a = wide.data.data() + i * 2, *b = narrow.data.data() + i;
        if (a[6] != b[3] || a[7] != b[3]) return -1;
        if (!b[3]) continue;
        for (size_t c = 0; c < 3; ++c)
            if (a[c * 2] != b[c] || a[c * 2 + 1] != b[c]) return -1;
    }
    return ns;
}

void* prepare_reference(const char* source_path) try {
    return new Image(decode(load(source_path), true, true, true));
} catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return nullptr;
}

void free_reference(void* reference) {
    delete static_cast<Image*>(reference);
}

long long verify_reference(const void* reference, const unsigned char* output, size_t size) try {
    return compare(*static_cast<const Image*>(reference), output, size);
} catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return -1;
}

long long verify_png_bytes(const char* source_path, const unsigned char* output, size_t size) try {
    return compare(decode(load(source_path), true, true, true), output, size);
} catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return -1;
}

long long verify_png(const char* source_path, const char* output_path) try {
    auto encoded = load(output_path);
    return verify_png_bytes(source_path, encoded.data(), encoded.size());
} catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return -1;
}
