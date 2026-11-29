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

struct model_dictionary {
	struct bt_matchfinder tree;
	size_t start, block;
	u32 hashes[2];
};

struct model_dictionary *lastpng_model_dict_new(size_t bytes)
{
	if (!bytes || bytes >= SOFT_MAX_BLOCK_LENGTH - 4)
		return NULL;
	struct model_dictionary *dict = libdeflate_aligned_malloc(malloc,
		MATCHFINDER_MEM_ALIGNMENT, sizeof(*dict));
	if (dict) {
		bt_matchfinder_init(&dict->tree);
		dict->start = dict->block = 0;
		dict->hashes[0] = dict->hashes[1] = 0;
	}
	return dict;
}

void lastpng_model_dict_free(struct model_dictionary *dict)
{
	libdeflate_aligned_free(free, dict);
}

/* The model reads only the hash heads. Advance them in the same order as
 * the BT matchfinder, including its one-position-ahead hash pipeline. */
static void advance_model_dictionary(struct bt_matchfinder *mf, const u8 *input,
				     size_t start, size_t stop, size_t end, u32 hashes[2])
{
	for (size_t p = start; p < stop; p++) {
		size_t pos = p % MATCHFINDER_WINDOW_SIZE;
		if (p && !pos)
			matchfinder_rebase((mf_pos_t *)mf, BT_MATCHFINDER_TOTAL_HASH_SIZE);
		if (end - p < BT_MATCHFINDER_REQUIRED_NBYTES)
			continue;
		mf_pos_t *bucket = mf->hash3_tab[hashes[0]];
		STATIC_ASSERT(BT_MATCHFINDER_HASH3_WAYS == 2);
		bucket[1] = bucket[0];
		bucket[0] = pos;
		mf->hash4_tab[hashes[1]] = pos;
		u32 word = get_unaligned_le32(input + p + 1);
		hashes[0] = lz_hash(word & 0xffffff, BT_MATCHFINDER_HASH3_ORDER);
		hashes[1] = lz_hash(word, BT_MATCHFINDER_HASH4_ORDER);
	}
}

/* Commit the preceding row, retaining the four-byte hash lookahead.
 * Each candidate then probes the same dictionary at eight sampled positions. */
void lastpng_model_dict_probe(struct model_dictionary *dict, const u8 *input,
			      size_t offset, const u8 *planes, size_t stride,
			      u8 stats[5][3], float occupancy[2])
{
	size_t stop = offset - MIN(offset, 4);
	advance_model_dictionary(&dict->tree, input, dict->start, stop, offset, dict->hashes);
	if (stop - dict->block > SOFT_MAX_BLOCK_LENGTH)
		dict->block = dict->start;
	dict->start = stop;
	occupancy[0] = (stop - dict->block) / (float)SOFT_MAX_BLOCK_LENGTH;
	occupancy[1] = (stop - dict->block) / (float)MATCH_CACHE_LENGTH;
	int base = stop ? (int)((stop - 1) & ~(size_t)(MATCHFINDER_WINDOW_SIZE - 1)) : 0;
	memset(stats, 0, 5 * 3);
	for (unsigned f = 0; f < 5; f++) {
		const u8 *row = planes + f * stride;
		for (unsigned a = 0; stride >= 5 && a < 8; a++) {
			size_t k = 1 + (2 * a + 1) * (stride - 5) / 16;
			u32 word = get_unaligned_le32(row + k);
			int at[3] = {
			    base + dict->tree.hash4_tab[lz_hash(word, BT_MATCHFINDER_HASH4_ORDER)],
			    base + dict->tree.hash3_tab[lz_hash(word & 0xffffff,
			                                   BT_MATCHFINDER_HASH3_ORDER)][0],
			    base + dict->tree.hash3_tab[lz_hash(word & 0xffffff,
			                                   BT_MATCHFINDER_HASH3_ORDER)][1]};
			unsigned longest = 0;
			for (unsigned j = 0; j < 3; j++) {
				if (at[j] < 0 || (size_t)at[j] >= offset ||
				    offset + k - at[j] > 32768)
					continue;
				unsigned n = 0;
				while (n < 16 && k + n < stride && (size_t)at[j] + n < offset &&
				       input[at[j] + n] == row[k + n])
					n++;
				longest = MAX(longest, n);
			}
			stats[f][0] += longest >= 3;
			stats[f][1] += longest >= 4;
			stats[f][2] += longest;
		}
	}
}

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
