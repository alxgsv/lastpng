#include <zopflipng_lib.h>
#include <chrono>
#include <fstream>
#include <iostream>
#include <iterator>

extern "C" long long encode_native(const char* preset, const char* path, const char* dest) try {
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
    std::ofstream out(dest, std::ios::binary);
    out.write(reinterpret_cast<const char*>(output.data()), output.size());
    out.close();
    return out ? std::chrono::duration_cast<std::chrono::nanoseconds>(dt).count() : -1;
} catch (const std::exception&) {
    return -1;
}
