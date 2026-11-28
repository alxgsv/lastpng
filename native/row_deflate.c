/* Private compressor symbols keep other encoders on upstream libdeflate.
 * Adler-32 uses the public function from the linked upstream library. */
#define libdeflate_alloc_compressor lastpng_alloc_compressor
#define libdeflate_alloc_compressor_ex lastpng_alloc_compressor_ex
#define libdeflate_free_compressor lastpng_free_compressor
#define libdeflate_deflate_compress lastpng_deflate_compress
#define libdeflate_deflate_compress_bound lastpng_deflate_compress_bound
#define libdeflate_zlib_compress lastpng_zlib_compress
#define libdeflate_zlib_compress_bound lastpng_zlib_compress_bound
#define libdeflate_get_compression_level lastpng_get_compression_level
#define libdeflate_default_malloc_func lastpng_default_malloc_func
#define libdeflate_default_free_func lastpng_default_free_func
#define libdeflate_aligned_malloc lastpng_aligned_malloc
#define libdeflate_aligned_free lastpng_aligned_free
#define libdeflate_set_memory_allocator lastpng_set_memory_allocator

#include "../vendor/libdeflate/lib/utils.c"
#include "../vendor/libdeflate/lib/deflate_compress.c"
#include "../vendor/libdeflate/lib/zlib_compress.c"

size_t lastpng_row_bound(size_t len)
{
	return libdeflate_zlib_compress_bound(NULL, len);
}

size_t lastpng_compress_rows(const void *src, size_t len, size_t stride,
			     void *dst, size_t capacity)
{
	struct libdeflate_compressor *c = libdeflate_alloc_compressor(10);
	size_t written;
	if (!c)
		return 0;
	c->row_distance = stride <= DEFLATE_MAX_MATCH_OFFSET ? (u32)stride : 0;
	written = libdeflate_zlib_compress(c, src, len, dst, capacity);
	libdeflate_free_compressor(c);
	return written;
}
