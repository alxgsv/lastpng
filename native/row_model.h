/* Static inputs to the Higher row policy. Only the eight dictionary inputs
 * depend on earlier decisions; compute those inside the emitting compressor. */
#include <math.h>

struct model_row {
	float sample[5][4], gap[5][3];
	u8 vote[3];
};

struct score_counts {
	u32 bytes[256], pairs[65536];
	u16 touched[65536];
};

static u64 count_log(u32 n)
{
	if (!n)
		return 0;
	unsigned k = bsr32(n);
	return (u64)n * k + 2 * (n - (1U << k));
}

static void describe_row(const u8 *planes, size_t stride, struct score_counts *counts,
                         struct model_row *row)
{
	size_t bytes = stride - 1, width = MIN(bytes, 12);
	int64_t score[5][3] = {{0}};
	for (unsigned f = 0; f < 5; f++) {
		const u8 *p = planes + f * stride;
		unsigned distinct = 0;
		counts->bytes[p[0]]++;
		for (size_t x = 1; x < stride; x++) {
			counts->bytes[p[x]]++;
			unsigned key = p[x - 1] * 256U + p[x];
			if (!counts->pairs[key]++)
				counts->touched[distinct++] = key;
		}
		for (unsigned j = 0; j < 256; j++) {
			score[f][0] += count_log(counts->bytes[j]);
			counts->bytes[j] = 0;
		}
		score[f][1] = -(int64_t)distinct;
		for (unsigned j = 0; j < distinct; j++) {
			unsigned key = counts->touched[j];
			score[f][2] += count_log(counts->pairs[key]);
			counts->pairs[key] = 0;
		}
		unsigned mag = 0, zeros = 0, small = 0, equal = 0;
		for (unsigned a = 0; a < 8; a++) {
			size_t k = 1 + (2 * a + 1) * (bytes - width) / 16;
			for (size_t i = 0; i < width; i++) {
				unsigned v = p[k + i], m = MIN(v, 256 - v);
				mag += m;
				zeros += v == 0;
				small += m <= 2;
				equal += i && v == p[k + i - 1];
			}
		}
		row->sample[f][0] = mag / (float)(8 * width * 128);
		row->sample[f][1] = zeros / (float)(8 * width);
		row->sample[f][2] = small / (float)(8 * width);
		row->sample[f][3] = width > 1 ? equal / (float)(8 * (width - 1)) : 0;
	}
	bool any = false;
	for (size_t i = 1; i < stride; i++)
		any |= planes[i] != 0;
	for (unsigned j = 0; j < 3; j++) {
		unsigned best = 0;
		for (unsigned f = 1; f < 5; f++)
			if (score[f][j] > score[best][j])
				best = f;
		row->vote[j] = any ? best : 0;
		for (unsigned f = 0; f < 5; f++)
			row->gap[f][j] = (float)((double)(score[best][j] - score[f][j]) / stride);
	}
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

/* Accumulate in training feature order, across independent hidden units. */
static void add_model_inputs(float hidden[24], const float *values, const float *weights,
                             unsigned count)
{
	for (unsigned i = 0; i < count; i++)
		for (unsigned j = 0; j < 24; j++)
			hidden[j] += values[i] * weights[i * 24 + j];
}

static unsigned model_filter(const struct bt_matchfinder *tree, const u8 *input, const u8 *planes,
                             const struct model_row *features, const float header_hidden[24],
                             const float *colors, const float *weights, const float pair_margins[2], unsigned totals[5][3],
                             size_t y, size_t height, size_t stride, unsigned bpp, size_t start,
                             size_t block, size_t used, unsigned last, unsigned run)
{
	float best = 0;
	unsigned winner = 0;
	size_t offset = y * stride, next = MIN(y + 1, height - 1), end = MIN(next + 8, height);
	int base = start ? (int)((start - 1) & ~(size_t)(MATCHFINDER_WINDOW_SIZE - 1)) : 0;
	float row_hidden[24];
	memcpy(row_hidden, header_hidden, sizeof(row_hidden));
	add_model_inputs(row_hidden, colors + 5 * y, weights + 18 * 24, 5);
	for (unsigned f = 0; f < 5; f++) {
		float x[62] = {0};
		memcpy(x + 23, features[y].sample[f], 4 * sizeof(float));
		memcpy(x + 27, features[next].sample[f], 2 * sizeof(float));
		memcpy(x + 29, features[MIN(y + 4, height - 1)].sample[f], 2 * sizeof(float));
		x[31 + f] = 1;
		x[36] = bpp / 8.f;
		x[37] = log2((double)stride) / 16;
		x[38] = (double)y / height;
		const u8 *row = planes + f * stride;
		for (unsigned a = 0; stride >= 5 && a < 8; a++) {
			size_t k = 1 + (2 * a + 1) * (stride - 5) / 16;
			u32 word = get_unaligned_le32(row + k);
			int at[3] = {
			    base + tree->hash4_tab[lz_hash(word, BT_MATCHFINDER_HASH4_ORDER)],
			    base + tree->hash3_tab[lz_hash(word & 0xffffff,
			                                   BT_MATCHFINDER_HASH3_ORDER)][0],
			    base + tree->hash3_tab[lz_hash(word & 0xffffff,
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
			x[39] += (longest >= 3) / 8.f;
			x[40] += (longest >= 4) / 8.f;
			x[41] += longest / 128.f;
		}
		x[42] = (start - block) / (float)SOFT_MAX_BLOCK_LENGTH;
		x[43] = used / (float)MATCH_CACHE_LENGTH;
		x[44] = MIN(offset, 32768) / 32768.f;
		x[45] = y && last == f;
		x[46] = x[45] * MIN(run, 32) / 32.f;
		size_t lo = y > 8 ? y - 8 : 0, hi = MIN(y + 9, height);
		for (unsigned j = 0; j < 3; j++) {
			double future = 0;
			unsigned votes = 0;
			for (size_t i = next; i < end; i++)
				future += features[i].gap[f][j];
			for (size_t i = lo; i < hi; i++)
				votes += features[i].vote[j] == f;
			x[47 + j] = features[y].gap[f][j];
			x[50 + j] = future / (end - next);
			x[53 + j] = features[y].vote[j] == f;
			x[56 + j] = votes / (float)(hi - lo);
			x[59 + j] = totals[f][j] / (float)height;
		}
		float score = x[23];
		float hidden[24];
		memcpy(hidden, row_hidden, sizeof(hidden));
		add_model_inputs(hidden, x + 23, weights + 23 * 24, 39);
		if (f == 0)
			add_model_inputs(hidden, pair_margins, weights + 62 * 24, 2);
		for (unsigned j = 0; j < 24; j++)
			score += MAX(hidden[j], 0) * weights[65 * 24 + j];
		if (!f || score < best) {
			best = score;
			winner = f;
		}
	}
	return winner;
}
