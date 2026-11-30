#include "png_read.hpp"
#include <webp/decode.h>
#include <webp/encode.h>
#include <string>

extern "C" const char* encoder_version(const char*) {
    const unsigned v = WebPGetEncoderVersion();
    static const std::string version = std::to_string(v >> 16) + "." +
        std::to_string((v >> 8) & 255) + "." + std::to_string(v & 255);
    return version.c_str();
}

static bool prepare_rgba8(Image& image) {
    if (image.width > WEBP_MAX_DIMENSION || image.height > WEBP_MAX_DIMENSION) return false;
    if (image.depth == 16) {
        for (size_t i = 0; i < image.data.size(); i += 2) {
            if (image.data[i] != image.data[i + 1]) return false;
            image.data[i / 2] = image.data[i];
        }
        image.data.resize(image.data.size() / 2);
    }
    return true;
}

extern "C" long long encode_native(const char* preset, const char* path,
    const unsigned char** data, size_t* size, void** owner) try {
    auto image = decode(load(path), true, true, true);
    if (!prepare_rgba8(image)) return -2;
    if (preset[0] < '0' || preset[0] > '9' || preset[1]) return -1;
    auto start = Clock::now();
    WebPConfig config;
    WebPPicture picture;
    if (!WebPConfigInit(&config) || !WebPConfigLosslessPreset(&config, preset[0] - '0') ||
        !WebPPictureInit(&picture)) return -1;
    config.exact = 1;
    picture.use_argb = 1;
    picture.width = image.width;
    picture.height = image.height;
    WebPMemoryWriter writer;
    WebPMemoryWriterInit(&writer);
    picture.writer = WebPMemoryWrite;
    picture.custom_ptr = &writer;
    bool ok = WebPPictureImportRGBA(&picture, image.data.data(), picture.width * 4) &&
        WebPEncode(&config, &picture);
    auto ns = elapsed(start);
    WebPPictureFree(&picture);
    if (!ok) {
        WebPMemoryWriterClear(&writer);
        return -1;
    }
    *data = writer.mem;
    *owner = writer.mem;
    *size = writer.size;
    return ns;
} catch (const std::exception&) {
    return -1;
}

extern "C" long long verify_native(const char* path, const unsigned char* data, size_t size) try {
    auto image = decode(load(path), true, true, true);
    WebPBitstreamFeatures features;
    if (!prepare_rgba8(image) || WebPGetFeatures(data, size, &features) != VP8_STATUS_OK ||
        features.format != 2 || features.width != int(image.width) ||
        features.height != int(image.height)) return -1;
    Bytes actual(image.data.size());
    if (!WebPDecodeRGBAInto(data, size, actual.data(), actual.size(), image.width * 4)) return -1;
    return actual == image.data ? 0 : -1;
} catch (const std::exception&) {
    return -1;
}

extern "C" void free_native(void* owner) {
    WebPFree(owner);
}
