#include "png_read.hpp"
#include "verify.h"

static long long compare(const Image& expected, const unsigned char* output, size_t size) {
    auto start = Clock::now();
    auto actual = decode({output, size}, true, false);
    auto ns = elapsed(start);
    if (expected.width != actual.width || expected.height != actual.height) return -1;
    if (actual.data == expected.data) return ns;
    for (size_t i = 0; i < actual.data.size(); i += 8) {
        const unsigned char *a = actual.data.data() + i, *e = expected.data.data() + i;
        if (std::memcmp(a+6, e+6, 2) || ((e[6] || e[7]) && std::memcmp(a,e,6))) return -1;
    }
    return ns;
}

void* prepare_reference(const char* source_path) try {
    return new Image(decode(load(source_path), true, true));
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
    return compare(decode(load(source_path), true, true), output, size);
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
