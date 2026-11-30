#include "image.hpp"
#include <avif/avif.h>
#include <memory>
#include <string>

extern "C" const char* encoder_version(const char*) {
    static const std::string version = [] {
        char codecs[256];
        avifCodecVersions(codecs);
        return std::string(avifVersion()) + " " + codecs;
    }();
    return version.c_str();
}

extern "C" long long encode_native(const char* preset, const ImageView* image_source,
    const unsigned char** data, size_t* size, void** owner) try {
    const auto& source = *image_source;
    if (source.width > 65536 || source.height > 65536) return -2;
    const bool gray = source.color == Gray || source.color == GrayAlpha;
    const bool alpha = source.color == GrayAlpha || source.color == RGBA;
    int speed;
    if (std::strcmp(preset, "10") == 0) speed = 10;
    else if (preset[0] >= '0' && preset[0] <= '9' && !preset[1]) speed = preset[0] - '0';
    else return -1;
    auto start = Clock::now();
    std::unique_ptr<avifImage, decltype(&avifImageDestroy)> image(
        avifImageCreate(source.width, source.height, gray ? 8 : 10,
            gray ? AVIF_PIXEL_FORMAT_YUV400 : AVIF_PIXEL_FORMAT_YUV444), avifImageDestroy);
    std::unique_ptr<avifEncoder, decltype(&avifEncoderDestroy)> encoder(avifEncoderCreate(), avifEncoderDestroy);
    if (!image || !encoder) return -1;
    image->yuvRange = AVIF_RANGE_FULL;
    image->matrixCoefficients = gray ? AVIF_MATRIX_COEFFICIENTS_BT601 : AVIF_MATRIX_COEFFICIENTS_YCGCO_RE;
    if (gray) {
        if (avifImageAllocatePlanes(image.get(), alpha ? AVIF_PLANES_ALL : AVIF_PLANES_YUV) != AVIF_RESULT_OK)
            return -1;
        for (unsigned y = 0; y < source.height; ++y) {
            const auto* row = source.pixels.data + y * (source.pixels.size / source.height);
            auto* luma = image->yuvPlanes[AVIF_CHAN_Y] + y * image->yuvRowBytes[AVIF_CHAN_Y];
            for (unsigned x = 0; x < source.width; ++x) {
                luma[x] = row[x * (alpha ? 2 : 1)];
                if (alpha) image->alphaPlane[y * image->alphaRowBytes + x] = row[x * 2 + 1];
            }
        }
    } else {
        avifRGBImage rgb;
        avifRGBImageSetDefaults(&rgb, image.get());
        rgb.depth = 8;
        rgb.format = alpha ? AVIF_RGB_FORMAT_RGBA : AVIF_RGB_FORMAT_RGB;
        rgb.pixels = const_cast<unsigned char*>(source.pixels.data);
        rgb.rowBytes = source.width * (alpha ? 4 : 3);
        if (avifImageRGBToYUV(image.get(), &rgb) != AVIF_RESULT_OK) return -1;
    }
    encoder->codecChoice = AVIF_CODEC_CHOICE_AOM;
    encoder->maxThreads = 1;
    encoder->speed = speed;
    encoder->minQuantizer = encoder->maxQuantizer = AVIF_QUANTIZER_LOSSLESS;
    encoder->minQuantizerAlpha = encoder->maxQuantizerAlpha = AVIF_QUANTIZER_LOSSLESS;
    avifRWData output = AVIF_DATA_EMPTY;
    auto result = avifEncoderWrite(encoder.get(), image.get(), &output);
    auto ns = elapsed(start);
    if (result != AVIF_RESULT_OK) {
        avifRWDataFree(&output);
        return -1;
    }
    *data = output.data;
    *size = output.size;
    *owner = output.data;
    return ns;
} catch (const std::exception&) {
    return -1;
}

extern "C" long long verify_native(const ImageView* image_source, const unsigned char* data, size_t size) try {
    const auto& source = *image_source;
    std::unique_ptr<avifImage, decltype(&avifImageDestroy)> image(avifImageCreateEmpty(), avifImageDestroy);
    std::unique_ptr<avifDecoder, decltype(&avifDecoderDestroy)> decoder(avifDecoderCreate(), avifDecoderDestroy);
    if (!image || !decoder) return -1;
    decoder->codecChoice = AVIF_CODEC_CHOICE_AOM;
    decoder->maxThreads = 1;
    if (avifDecoderReadMemory(decoder.get(), image.get(), data, size) != AVIF_RESULT_OK ||
        image->width != source.width || image->height != source.height) return -1;
    Bytes actual(source.pixels.size);
    avifRGBImage rgb;
    avifRGBImageSetDefaults(&rgb, image.get());
    rgb.depth = 8;
    rgb.pixels = actual.data();
    rgb.rowBytes = source.width * 4;
    if (avifImageYUVToRGB(image.get(), &rgb) != AVIF_RESULT_OK) return -1;
    return std::memcmp(actual.data(), source.pixels.data, actual.size()) == 0 ? 0 : -1;
} catch (const std::exception&) {
    return -1;
}

extern "C" void free_native(void* owner) {
    avifFree(owner);
}
