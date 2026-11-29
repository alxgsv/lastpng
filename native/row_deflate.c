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

#ifndef LASTPNG_ROW_RESEARCH
#include "row_predict.h"
#include "row_model.h"

/* Generate any span of an ordinary PNG row directly from its source bytes. */
static void filter_span(const u8 *raw, const u8 *above, unsigned bpp, unsigned f,
			size_t begin, size_t end, u8 *out)
{
	if (!f) {
		memcpy(out + begin, raw + begin, end - begin);
		return;
	}
	for (; begin < end && begin < bpp; begin++) {
		int b = above[begin];
		out[begin] = raw[begin] - (f == 1 ? 0 : f == 3 ? b/2 : b);
	}
	switch (f) {
	case 1:
		for (size_t x = begin; x < end; x++)
			out[x] = raw[x] - raw[x-bpp];
		break;
	case 2:
		for (size_t x = begin; x < end; x++)
			out[x] = raw[x] - above[x];
		break;
	case 3:
		for (size_t x = begin; x < end; x++)
			out[x] = raw[x] - (raw[x-bpp] + above[x])/2;
		break;
	case 4:
		for (size_t x = begin; x < end; x++) {
			int a = raw[x-bpp], b = above[x], c = above[x-bpp];
			int pa = abs(b-c), pb = abs(a-c), pc = abs(a+b-2*c);
			out[x] = raw[x] - (pa <= pb && pa <= pc ? a : pb <= pc ? b : c);
		}
	}
}

/* Generate one row of alternatives. For hidden RGB, each alternative needs
 * its own reconstructed left pixel; the next row inherits only the winner. */
static void filter_candidates(const u8 *raw, const u8 *above, size_t bytes,
			      unsigned bpp, u8 *rows, u8 *recon)
{
	size_t stride = bytes + 1;
	for (unsigned f = 0; f < 5; f++)
		rows[f * stride] = f;
	for (size_t x = 0; x < bytes; x++) {
		int b = above[x], corner = x >= bpp ? above[x-bpp] : 0;
		for (unsigned f = 0; f < 5; f++) {
			const u8 *left_row = recon ? recon + f * bytes : raw;
			int a = x >= bpp ? left_row[x-bpp] : 0;
			int pa = abs(b - corner), pb = abs(a - corner);
			int pc = abs(a + b - 2 * corner);
			int predictors[] = {0, a, b, (a+b)/2,
					    pa <= pb && pa <= pc ? a : pb <= pc ? b : corner};
			u8 value = raw[x];
			if (recon) {
				if ((x & 3) != 3 && !raw[x | 3])
					value = predictors[f];
				recon[f * bytes + x] = value;
			}
			rows[f * stride + 1 + x] = value - predictors[f];
		}
	}
}

/* A single position per four-byte hash in the committed image and in the
 * candidate row. Positions are stored plus one so zero denotes no match. */
struct lz_filter_history {
	size_t committed[32768], local[4096];
	u32 generation[4096], epoch;
};

static u64 lz_row_bits(struct lz_filter_history *history, const u8 *input,
		       size_t start, size_t stride)
{
	if (++history->epoch == 0) {
		memset(history->generation, 0, sizeof(history->generation));
		history->epoch = 1;
	}
	u64 bits = 0;
	for (size_t pos = start; pos < start + stride;) {
		const u8 *s = input + pos;
		u32 limit = MIN(start + stride - pos, DEFLATE_MAX_MATCH_LEN);
		u32 best = 0, distance = 0;
		if (limit >= 4) {
			u32 word = get_unaligned_le32(s);
			u32 hash = lz_hash(word, 15), slot = hash & 4095;
			size_t candidates[] = {
				history->committed[hash],
				history->generation[slot] == history->epoch ? history->local[slot] : 0,
				pos >= stride ? pos - stride + 1 : 0,
				pos,
			};
			history->local[slot] = pos + 1;
			history->generation[slot] = history->epoch;
			for (unsigned i = 0; i < ARRAY_LEN(candidates); i++) {
				if (!candidates[i])
					continue;
				size_t off = pos + 1 - candidates[i];
				if (off > DEFLATE_MAX_MATCH_OFFSET ||
				    (best && s[best-1] != (s-off)[best-1]) ||
				    get_unaligned_le32(s-off) != word)
					continue;
				u32 len = lz_extend(s, s-off, 4, limit);
				if (len > best || (len == best && off < distance)) {
					best = len;
					distance = off;
				}
				if (best == limit && distance == 1)
					break;
			}
		}
		if (best) {
			u32 slot = deflate_length_slot[best];
			bits += (slot + 257 <= 279 ? 7 : 8) + deflate_extra_length_bits[slot]
				+ 5 + deflate_extra_offset_bits[deflate_get_offset_slot(distance)];
			pos += best;
		} else {
			bits += 8 + (*s >= 144);
			pos++;
		}
	}
	return bits;
}

bool lastpng_lz_filter(const u8 *pixels, size_t bytes, size_t height,
                       unsigned bpp, bool hidden_rgb, u8 *input)
{
	size_t stride = bytes + 1;
	if (stride > SIZE_MAX / 5)
		return false;
	struct lz_filter_history *history = calloc(1, sizeof(*history));
	u8 *rows = malloc(5 * stride), *previous = calloc(bytes, 1);
	u8 *recon = hidden_rgb ? malloc(5 * bytes) : NULL;
	bool ok = history && rows && previous && (!hidden_rgb || recon);
	if (ok) {
		const u8 *above = previous;
		for (size_t y = 0; y < height; y++) {
			size_t start = y * stride;
			const u8 *raw = pixels + y * bytes;
			filter_candidates(raw, above, bytes, bpp, rows, recon);
			u64 lowest = UINT64_MAX;
			unsigned best = 0;
			for (unsigned f = 0; f < 5; f++) {
				memcpy(input + start, rows + f * stride, stride);
				u64 bits = lz_row_bits(history, input, start, stride);
				if (bits < lowest) {
					lowest = bits;
					best = f;
				}
			}
			memcpy(input + start, rows + best * stride, stride);
			/* Include four-grams that cross the previous row boundary. */
			for (size_t p = start > 3 ? start - 3 : 0; p + 4 <= start + stride; p++)
				history->committed[lz_hash(get_unaligned_le32(input+p), 15)] = p + 1;
			if (recon)
				memcpy(previous, recon + best * bytes, bytes);
			else
				above = raw;
		}
	}
	free(recon);
	free(previous);
	free(rows);
	free(history);
	return ok;
}

static size_t predict_zlib(const u8 *pixels, size_t bytes, size_t height,
			    unsigned bpp, bool hidden_rgb, u8 *out, size_t capacity,
			    const float *weights, const float *header, const float *colors, int effort)
{
	size_t stride = bytes + 1;
	if (!bytes || bytes >= SOFT_MAX_BLOCK_LENGTH - 4 || !height ||
	    height > INT32_MAX / stride || capacity <= ZLIB_MIN_OVERHEAD)
		return 0;
	struct libdeflate_compressor *c = libdeflate_alloc_compressor(effort);
	struct preview *v = weights ? NULL : calloc(1, sizeof(*v) + 2*(stride+4)*sizeof(int32_t));
	u8 *input = malloc(height * stride);
	u8 *rows = malloc(5 * stride);
	u8 *previous = calloc(bytes, 1);
	u8 *recon = hidden_rgb ? malloc(5 * bytes) : NULL;
	u32 *cost = weights ? NULL : malloc((stride + 5) * sizeof(*cost));
	struct model_row *features = weights ? calloc(height,sizeof(*features)) : NULL;
	struct score_counts *counts = weights ? calloc(1,sizeof(*counts)) : NULL;
	unsigned votes[5][3]={{0}}, last=0, run=0;
	float header_hidden[24];
	struct lz_match *trial = weights ? NULL :
		malloc((stride + 4) * (DEFLATE_MAX_MATCH_LEN + 1) * sizeof(*trial));
	size_t written = 0;
	if (!c || !input || !rows || !previous || (hidden_rgb && !recon) ||
	    (weights ? (!features || !counts) : (!v || !cost || !trial)))
		goto done;
	if (weights) {
		memcpy(header_hidden, weights + 64 * 24, sizeof(header_hidden));
		add_model_inputs(header_hidden, header, weights, 18);
		for (size_t y=0;y<height;y++) {
			const u8 *raw=pixels+y*bytes;
			for (unsigned f = 0; f < 5; f++) {
				rows[f*stride] = f;
				filter_span(raw, y ? raw-bytes : previous, bpp, f, 0, bytes,
					    rows + f*stride + 1);
			}
			describe_row(rows,stride,counts,&features[y]);
			for (unsigned j=0;j<3;j++) votes[features[y].vote[j]][j]++;
		}
	} else {
		v->tree = &c->p.n.bt_mf;
		v->previous3 = (int32_t *)(v + 1);
		v->previous = v->previous3 + stride + 4;
	}
	struct deflate_output_bitstream os = {.next = out + 2, .end = out + capacity - 4};
	bt_matchfinder_init(&c->p.n.bt_mf);
	deflate_near_optimal_init_stats(c);
	deflate_set_costs_from_codes(c, &c->static_codes.lens);
	u32 hashes[2] = {0};
	size_t start = 0, used = 0, block = 0;
	const u8 *above = previous;
	for (size_t y = 0; y < height; y++) {
		const u8 *raw = pixels + y*bytes;
		/* Eight dictionary probes inspect at most 128 bytes per candidate.
		 * On wide ordinary rows, materialize just these spans before voting. */
		bool sparse = weights && !recon && bytes >= 512;
		if (sparse) {
			for (unsigned a = 0; a < 8; a++) {
				size_t begin = (2*a + 1) * (stride - 5) / 16;
				for (unsigned f = 0; f < 5; f++)
					filter_span(raw, above, bpp, f, begin, MIN(begin + 16, bytes),
						    rows + f*stride + 1);
			}
		} else {
			filter_candidates(raw, above, bytes, bpp, rows, recon);
		}
		size_t end = (y + 1) * stride;
		if (weights && recon) {
			for (unsigned j = 0; j < 3; j++)
				votes[features[y].vote[j]][j]--;
			describe_row(rows, stride, counts, &features[y]);
			for (unsigned j = 0; j < 3; j++)
				votes[features[y].vote[j]][j]++;
		}
		size_t stop = y + 1 == height ? end : end - MIN(end, 4);
		unsigned f = weights ? model_filter(&c->p.n.bt_mf,input,rows,features,header_hidden,colors,
					weights,header+18,votes,y,height,stride,bpp,start,block,used,last,run)
				     : choose_row_filter(c, v, rows, input, stride, start, stop, end,
					       hashes, trial, cost, SCORE_MARGIN, 4, NULL, NULL);
		run = y && last==f ? run+1 : 1;
		last=f;
		if (sparse) {
			input[y*stride] = f;
			filter_span(raw, above, bpp, f, 0, bytes, input + y*stride + 1);
		} else {
			memcpy(input + y*stride, rows + f*stride, stride);
		}
		if (recon)
			memcpy(previous, recon + f*bytes, bytes);
		else
			above = raw;
		if (weights) {
			advance_model_dictionary(&c->p.n.bt_mf, input, start, stop, end, hashes);
			if (stop - block > SOFT_MAX_BLOCK_LENGTH)
				block = start;
			start = stop;
			/* One literal marker per byte is the floor for match-cache use. */
			used = start - block;
			continue;
		}
		size_t kept = search_row(c, input, start, stop, end, hashes, trial, NULL, FULL_SEARCH);
		if (kept > MATCH_CACHE_LENGTH)
			goto done;
		if (stop - block > SOFT_MAX_BLOCK_LENGTH || used + kept > MATCH_CACHE_LENGTH) {
			flush_rows(c, &os, input, block, start, stride, used, false);
			if (os.overflow)
				goto done;
			deflate_near_optimal_save_stats(c);
			deflate_near_optimal_init_stats(c);
			deflate_set_costs_from_codes(c, &c->static_codes.lens);
			used = 0;
			block = start;
		}
		memcpy(c->p.n.match_cache + used, trial, kept * sizeof(*trial));
		used += kept;
		start = stop;
	}
	if (weights) {
		/* Row selection uses the live dictionary and cache occupancy. Once the
		 * filters are fixed, the final parser can match across every row. */
		c->row_distance = stride <= DEFLATE_MAX_MATCH_OFFSET ? (u32)stride : 0;
		written = libdeflate_zlib_compress(c, input, height * stride, out, capacity);
		goto done;
	}
	flush_rows(c, &os, input, block, start, stride, used, true);
	if (!os.overflow && (!os.bitcount || os.next < os.end)) {
		if (os.bitcount)
			*os.next++ = os.bitbuf;
		put_unaligned_be16(0x78da, out);
		put_unaligned_be32(libdeflate_adler32(1, input, height * stride), os.next);
		written = (os.next - out) + 4;
	}
done:
	free(features);
	free(counts);
	libdeflate_free_compressor(c);
	free(v);
	free(input);
	free(rows);
	free(previous);
	free(recon);
	free(cost);
	free(trial);
	return written;
}

size_t lastpng_predict_zlib(const u8 *pixels, size_t bytes, size_t height,
			    unsigned bpp, bool hidden_rgb, u8 *out, size_t capacity)
{
	return predict_zlib(pixels,bytes,height,bpp,hidden_rgb,out,capacity,NULL,NULL,NULL,11);
}

size_t lastpng_model_zlib(const u8 *pixels, size_t bytes, size_t height, unsigned bpp,
			  bool hidden_rgb, u8 *out, size_t capacity, const float *weights,
			  const float *header, const float *colors)
{
	return predict_zlib(pixels,bytes,height,bpp,hidden_rgb,out,capacity,weights,header,colors,11);
}
#endif

size_t lastpng_row_bound(size_t len)
{
	return libdeflate_zlib_compress_bound(NULL, len);
}

/* Exact zlib stream length without emitting the stream. */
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

/* One hash bucket can be overwritten per consumed byte. Longer branches
 * use a bulk copy; a window slide cannot be undone by a bucket journal. */
#define FORK_JOURNAL_LIMIT (2048 + DEFLATE_MAX_MATCH_LEN + HT_MATCHFINDER_REQUIRED_NBYTES)
struct lastpng_fork {
	struct libdeflate_compressor *saved, *branch;
	struct deflate_fast_cursor pos;
	struct deflate_output_bitstream prefix;
	struct ht_undo_entry undo[FORK_JOURNAL_LIMIT];
};

struct lastpng_fork *lastpng_fork_alloc(void)
{
	struct lastpng_fork *f = malloc(sizeof(*f));
	if (f) {
		f->saved = libdeflate_alloc_compressor(1);
		f->branch = libdeflate_alloc_compressor(1);
		if (!f->saved || !f->branch) {
			libdeflate_free_compressor(f->saved);
			libdeflate_free_compressor(f->branch);
			free(f);
			return NULL;
		}
	}
	return f;
}

void lastpng_fork_free(struct lastpng_fork *f)
{
	libdeflate_free_compressor(f->saved);
	libdeflate_free_compressor(f->branch);
	free(f);
}

/* The caller keeps the input, common prefix, total length and output buffer
 * stable across branches. Match extension and skip-byte hash lookahead must
 * both stay inside the common prefix until the checkpoint. */
void lastpng_fork_prepare(struct lastpng_fork *f, const u8 *in, size_t len,
			  size_t common, u8 *out, size_t capacity)
{
	const size_t guard = DEFLATE_MAX_MATCH_LEN + HT_MATCHFINDER_REQUIRED_NBYTES;
	f->pos = (struct deflate_fast_cursor){0};
	f->prefix = (struct deflate_output_bitstream){.next = out, .end = out + capacity};
	if (len > f->saved->max_passthrough_size)
		deflate_fast_init(f->saved);
	if (common > guard)
		deflate_fast_run(f->saved, in, len, &f->prefix, &f->pos, common - guard, NULL);
}

size_t lastpng_fork_finish(struct lastpng_fork *f, const u8 *in, size_t len,
			   u8 *out, size_t capacity, bool size_only)
{
	struct deflate_fast_cursor pos = f->pos;
	struct deflate_output_bitstream os = f->prefix;
	struct libdeflate_compressor *c = f->saved;
	if (len <= c->max_passthrough_size || (!pos.next && len > FORK_JOURNAL_LIMIT)) {
		if (size_only)
			return lastpng_probe_size(c, in, len) - ZLIB_MIN_OVERHEAD;
		return libdeflate_deflate_compress(c, in, len, out, capacity);
	}
	if (size_only) {
		os.measured_bytes = os.next - out;
		os.next = os.end = NULL;
		os.bitbuf = 0;
	}
	/* In a single window there cannot be an intermediate fast block:
	 * each match consumes at least four bytes. Thus completed prefix
	 * sequences stay intact while the branch appends to their array. */
	STATIC_ASSERT(FAST_SEQ_STORE_LENGTH * HT_MATCHFINDER_MIN_MATCH_LEN >= MATCHFINDER_WINDOW_SIZE);
	if (len <= MATCHFINDER_WINDOW_SIZE && len - pos.next <= FORK_JOURNAL_LIMIT) {
		struct ht_undo_entry *end = f->undo;
		struct deflate_freqs freqs = c->freqs;
		u32 literals = c->p.f.sequences[pos.seq].litrunlen_and_length;
		deflate_fast_run(c, in, len, &os, &pos, len, &end);
		while (end != f->undo) {
			--end;
			memcpy(c->p.f.ht_mf.hash_tab[end->hash], end->old, sizeof(end->old));
		}
		c->freqs = freqs;
		c->p.f.sequences[f->pos.seq].litrunlen_and_length = literals;
	} else {
		struct libdeflate_compressor *b = f->branch;
		b->p.f.ht_mf = c->p.f.ht_mf;
		b->freqs = c->freqs;
		if (!size_only)
			memcpy(b->p.f.sequences, c->p.f.sequences, pos.seq * sizeof(*b->p.f.sequences));
		b->p.f.sequences[pos.seq].litrunlen_and_length =
			c->p.f.sequences[pos.seq].litrunlen_and_length;
		deflate_fast_run(b, in, len, &os, &pos, len, NULL);
	}
	if (size_only)
		return os.measured_bytes + (os.bitcount != 0);
	if (os.overflow)
		return 0;
	if (os.bitcount)
		*os.next++ = os.bitbuf;
	return os.next - out;
}
