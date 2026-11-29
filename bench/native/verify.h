#pragma once
#include <stddef.h>
#ifdef __cplusplus
extern "C" {
#endif
long long verify_png(const char* source_path, const char* output_path);
long long verify_png_bytes(const char* source_path, const unsigned char* output, size_t size);
void* prepare_reference(const char* source_path);
void free_reference(void* reference);
long long verify_reference(const void* reference, const unsigned char* output, size_t size);
#ifdef __cplusplus
}
#endif
