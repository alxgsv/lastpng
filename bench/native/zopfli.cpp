#include <zopflipng_lib.h>
#include <chrono>
#include <fstream>
#include <iostream>
#include <iterator>

extern "C" const char* encoder_version(const char*) {
    return BENCH_ZOPFLI_VERSION " git " BENCH_ZOPFLI_COMMIT;
}

extern "C" long long encode_native(const char* preset, const char* path,
    const unsigned char** data, size_t* size, void** owner) try {
    std::ifstream in(path, std::ios::binary);
    if (!in) return -1;
    std::vector<unsigned char> input(std::istreambuf_iterator<char>(in), {}), output;
    ZopfliPNGOptions opts;
    opts.lossy_transparent = true;
    opts.lossy_8bit = false;
    if (std::string(preset) != "default") opts.num_iterations = opts.num_iterations_large = std::stoi(preset);
    auto start = std::chrono::steady_clock::now();
    int error = ZopfliPNGOptimize(input, opts, false, &output);
    auto dt = std::chrono::steady_clock::now() - start;
    if (error) return -1;
    auto* buffer = new std::vector<unsigned char>(std::move(output));
    *data = buffer->data();
    *size = buffer->size();
    *owner = buffer;
    return std::chrono::duration_cast<std::chrono::nanoseconds>(dt).count();
} catch (const std::exception&) {
    return -1;
}

extern "C" void free_native(void* owner) {
    delete static_cast<std::vector<unsigned char>*>(owner);
}
