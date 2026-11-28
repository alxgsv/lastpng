/* Private compressor symbols keep the benchmark's upstream library separate. */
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

/* The effort-2 filter probe only compares zlib stream lengths. */
size_t lastpng_probe_size(struct libdeflate_compressor *c, const void *src, size_t len)
{
	struct deflate_output_bitstream os = {0};
	if (len <= c->max_passthrough_size)
		return ZLIB_MIN_OVERHEAD + 5 + len;
	c->impl(c, src, len, &os);
	return ZLIB_MIN_OVERHEAD + os.measured_bytes + (os.bitcount != 0);
}

size_t lastpng_compress_rows(int effort, const void *src, size_t len, size_t stride,
			     void *dst, size_t capacity)
{
	struct libdeflate_compressor *c = libdeflate_alloc_compressor(effort);
	size_t written;
	if (!c)
		return 0;
	c->row_distance = stride <= DEFLATE_MAX_MATCH_OFFSET ? (u32)stride : 0;
	written = libdeflate_zlib_compress(c, src, len, dst, capacity);
	libdeflate_free_compressor(c);
	return written;
}
