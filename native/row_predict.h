enum { FULL_SEARCH = 100, LOCAL_CHAIN, TOP_TWO, TOP_THREE, TOP_FOUR,
       SCORE_MARGIN, VERIFY_UNCERTAIN };
/* A branch reads untouched slots from the committed tree. Writes live only
 * in its per-worker scratch array; changing the epoch discards the branch.
 * Absolute positions also avoid copying/rebasing the tree at 32 KiB. */
struct preview {
	struct { u32 epoch; int32_t position; } slot[sizeof(struct bt_matchfinder) / sizeof(mf_pos_t)];
	const struct bt_matchfinder *tree;
	int32_t original_base, base;
	u32 epoch;
	/* A full search stores the last input position; the local chain
	 * stores a tagged offset in the current row in the same arrays. */
	u64 last3[1 << BT_MATCHFINDER_HASH3_ORDER], last4[1 << BT_MATCHFINDER_HASH4_ORDER];
	int32_t *previous3, *previous;
	size_t start;
	bool uncertain;
};

static inline size_t slot_index(struct preview *v, const mf_pos_t *ptr)
{
	return ((uintptr_t)ptr - (uintptr_t)v->tree) / sizeof(*ptr);
}

static inline mf_pos_t preview_load(struct preview *v, const mf_pos_t *ptr)
{
	size_t i = slot_index(v, ptr);
	int32_t absolute = v->slot[i].epoch == v->epoch ?
		v->slot[i].position : v->original_base + *ptr;
	return MAX(absolute - v->base, (int32_t)MATCHFINDER_INITVAL);
}

static inline void preview_store(struct preview *v, const mf_pos_t *ptr, mf_pos_t value)
{
	size_t i = slot_index(v, ptr);
	v->slot[i].epoch = v->epoch;
	v->slot[i].position = v->base + value;
}

/* The chain predictor never changes any binary-tree child. Store just
 * its row-local hash heads. Old entries are rejected by the epoch tag. */
static inline struct lz_match *probe_chain(struct preview *v, const u8 *input,
	size_t p, u32 hashes[2], u32 limit, u32 nice, bool record, struct lz_match *next)
{
	u32 h3 = hashes[0], h4 = hashes[1];
	const u8 *s = input + p;
	u32 word = get_unaligned_le32(s + 1);
	hashes[0] = lz_hash(word & 0xffffff, BT_MATCHFINDER_HASH3_ORDER);
	hashes[1] = lz_hash(word, BT_MATCHFINDER_HASH4_ORDER);
	u64 tag = (u64)v->epoch << 32;
	unsigned rel = p - v->start;
	u64 h = v->last3[h3];
	int first = h >= tag ? (int)(v->start + (u32)h)
			     : v->original_base + v->tree->hash3_tab[h3][0];
	v->last3[h3] = tag + rel;
	v->previous3[rel] = first;
	int cutoff = (int)p - (int)MATCHFINDER_WINDOW_SIZE;
	if (record && first > cutoff) {
		u32 seq = load_u24_unaligned(s);
		if (seq == load_u24_unaligned(input + first))
			*next++ = (struct lz_match){3, p - first};
		else {
			int second = h >= tag ? v->previous3[(u32)h]
					     : v->original_base + v->tree->hash3_tab[h3][1];
			if (second > cutoff && seq == load_u24_unaligned(input + second))
				*next++ = (struct lz_match){3, p - second};
		}
	}
	h = v->last4[h4];
	int node = h >= tag ? (int)(v->start + (u32)h)
			    : v->original_base + v->tree->hash4_tab[h4];
	v->last4[h4] = tag + rel;
	v->previous[rel] = node;
	u32 best = 3;
	for (int depth = 8; record && node > cutoff && depth; ) {
		const u8 *src = input + node;
		u32 len = lz_extend(s, src, 0, limit);
		if (len > best) {
			*next++ = (struct lz_match){len, p - node};
			best = len;
			if (len >= nice)
				break;
		}
		if (node >= (int)v->start) {
			v->uncertain = true;
			node = v->previous[node - v->start];
		} else {
			unsigned child = 2 * ((unsigned)node & (MATCHFINDER_WINDOW_SIZE - 1));
			node = v->original_base + v->tree->child_tab[child + (src[len] < s[len])];
		}
		if (!--depth && node > cutoff)
			v->uncertain = true;
	}
	return next;
}

#undef BT_STORE
#define BT_ADVANCE preview_advance
#define BT_CONTEXT , struct preview *v
#define BT_LOAD(ptr) preview_load(v, ptr)
#define BT_STORE(ptr, value) preview_store(v, ptr, value)
#include "../vendor/libdeflate/lib/bt_matchfinder_search.h"
#undef BT_ADVANCE
#undef BT_CONTEXT
#undef BT_LOAD
#undef BT_STORE
#ifdef LASTPNG_ROW_RESEARCH
#define BT_STORE(ptr, value) do { touch_bucket(ptr); *(ptr) = (value); } while (0)
#else
#define BT_STORE(ptr, value) (*(ptr) = (value))
#endif

/* Read a tree whose key has its last use in this branch. Its new root and
 * links can never affect another lookup. At depth one only the root matters
 * even on repeated keys. The hash-3 buckets have independent lifetimes. */
static struct lz_match *probe_terminal(struct preview *v, struct bt_matchfinder *mf,
	const u8 *base, int pos, u32 p, u32 hashes[2], unsigned depth,
	u32 limit, u32 nice, bool record, struct lz_match *next)
{
	const u8 *s = base + pos;
	u32 hash3 = hashes[0], hash4 = hashes[1], word = get_unaligned_le32(s+1);
	hashes[0] = lz_hash(word & 0xffffff, BT_MATCHFINDER_HASH3_ORDER);
	hashes[1] = lz_hash(word, BT_MATCHFINDER_HASH4_ORDER);
	mf_pos_t *pair = mf->hash3_tab[hash3];
	int cutoff = pos - (int)MATCHFINDER_WINDOW_SIZE;
	int first = preview_load(v, pair);
	if (record && first > cutoff) {
		int n = first;
		if (load_u24_unaligned(s) != load_u24_unaligned(base+n))
			n = preview_load(v, pair+1);
		if (n > cutoff && load_u24_unaligned(s) == load_u24_unaligned(base+n))
			*next++ = (struct lz_match){3, pos-n};
	}
	if (v->last3[hash3] != p) {
		preview_store(v, pair, pos);
		preview_store(v, pair+1, first);
	}
	int node = preview_load(v, &mf->hash4_tab[hash4]);
	if (v->last4[hash4] != p)
		preview_store(v, &mf->hash4_tab[hash4], pos);
	u32 best = 3;
	while (record && node > cutoff && depth--) {
		const u8 *src = base + node;
		u32 len = lz_extend(s, src, 0, limit);
		if (len > best) {
			*next++ = (struct lz_match){len, pos-node};
			best = len;
			if (len >= nice)
				break;
		}
		node = preview_load(v, src[len] < s[len] ?
			bt_right_child(mf, node) : bt_left_child(mf, node));
		if (!depth && node > cutoff)
			v->uncertain = true;
	}
	return next;
}

/* Cache one marker per byte, preceded by the matches starting there.
 * Keep four trailing positions pending until the next row supplies hash
 * lookahead. The row scorer sees these four bytes as literals for now. */
static forceinline size_t search_row(struct libdeflate_compressor *c, u8 *input,
			 size_t start, size_t stop, size_t end, u32 hashes[2],
			 struct lz_match *cache, struct preview *v, unsigned depth)
{
	struct lz_match *next = cache;
	size_t skip_until = start;
	if (v) {
		if (++v->epoch == 0) {
			memset(v->slot, 0, sizeof(v->slot));
			memset(v->last3, 0, sizeof(v->last3));
			memset(v->last4, 0, sizeof(v->last4));
			v->epoch++;
		}
		v->start = start;
		v->uncertain = false;
		v->original_base = start ? (start - 1) & ~(MATCHFINDER_WINDOW_SIZE - 1) : 0;
		v->base = v->original_base;
		u32 h3 = hashes[0], h4 = hashes[1];
		for (size_t p = start; depth != LOCAL_CHAIN && p < stop && end-p >= BT_MATCHFINDER_REQUIRED_NBYTES; p++) {
			v->last3[h3] = p;
			v->last4[h4] = p;
			u32 word = get_unaligned_le32(input+p+1);
			h3 = lz_hash(word & 0xffffff, BT_MATCHFINDER_HASH3_ORDER);
			h4 = lz_hash(word, BT_MATCHFINDER_HASH4_ORDER);
		}
	}
	for (size_t p = start; p < stop; p++) {
		if (v && p < skip_until && skip_until >= stop) {
			for (; p < stop; p++)
				*next++ = (struct lz_match){0, input[p]};
			break;
		}
		size_t pos = p % MATCHFINDER_WINDOW_SIZE;
		const u8 *base = input + (p - pos);
		if (!pos && p) {
			if (v) {
				v->base = p;
			} else {

#ifdef LASTPNG_ROW_RESEARCH
				if (active)
					for (unsigned i = 0; i < PAGES; i++)
						touch_bucket(active->base + i * PAGE);
#endif
				bt_matchfinder_slide_window(&c->p.n.bt_mf);
			}
		}
		u32 limit = MIN(end - p, DEFLATE_MAX_MATCH_LEN);
		u32 nice = MIN(limit, c->nice_match_length);
		struct lz_match *first = next;
		if (limit >= BT_MATCHFINDER_REQUIRED_NBYTES) {
			bool chain = depth == LOCAL_CHAIN;
			bool terminal = v && (depth == 1 || chain || v->last4[hashes[1]] == p);
			if (v && chain) {
				next = probe_chain(v, input, p, hashes, limit, nice, p >= skip_until, next);
				if (next > first && next[-1].length >= nice)
					skip_until = p + next[-1].length;
			} else if (terminal) {
				next = probe_terminal(v, &c->p.n.bt_mf, base, pos, p, hashes,
						      depth, limit, nice, p >= skip_until, next);
				if (next > first && next[-1].length >= nice)
					skip_until = p + next[-1].length;
			} else if (v) {
				bool record = p >= skip_until;
				next = preview_advance(&c->p.n.bt_mf, base, pos,
					record ? limit : nice, nice, depth, hashes, next, record, v);
				if (next > first && next[-1].length >= nice)
					skip_until = p + next[-1].length;
			} else if (p < skip_until) {
				bt_matchfinder_skip_byte(&c->p.n.bt_mf, base, pos, nice,
							 c->max_search_depth, hashes);
			} else {
				next = bt_matchfinder_get_matches(&c->p.n.bt_mf, base, pos,
					limit, nice, c->max_search_depth, hashes, next);
				if (next > first && next[-1].length >= nice)
					skip_until = p + next[-1].length;
			}
			/* A truncated comparison cannot establish ordering beyond
			 * the current row. Do not inherit subtrees on a short key. */
			if (!terminal && nice < c->nice_match_length) {
				mf_pos_t *left = bt_left_child(&c->p.n.bt_mf, pos);
				mf_pos_t *right = bt_right_child(&c->p.n.bt_mf, pos);
				if (v) {
					preview_store(v, left, MATCHFINDER_INITVAL);
					preview_store(v, right, MATCHFINDER_INITVAL);
				} else {
					BT_STORE(left, MATCHFINDER_INITVAL);
					BT_STORE(right, MATCHFINDER_INITVAL);
				}
			}
		}
		*next = (struct lz_match){next - first, input[p]};
		next++;
	}
	size_t committed = next - cache;
	for (size_t p = stop; p < end; p++)
		*next++ = (struct lz_match){0, input[p]};
	return committed;
}

/* Once later rows are known, a cached distance that reached the row edge
 * may match further. Extend that distance without consulting the dictionary. */
static void flush_rows(struct libdeflate_compressor *c, struct deflate_output_bitstream *os,
		       const u8 *input, size_t block, size_t end, size_t stride,
		       size_t used, bool final)
{
	struct lz_match *cache_end = c->p.n.match_cache + used;
	struct lz_match *next = cache_end;
	for (size_t p = end; p-- > block;) {
		unsigned n = (--next)->length;
		if (n) {
			struct lz_match *m = next - 1;
			size_t limit = MIN(end - p, DEFLATE_MAX_MATCH_LEN);
			if (m->length < limit && (p + m->length) % stride == 0)
				m->length = lz_extend(input+p, input+(p-m->offset), m->length, limit);
		}
		next -= n;
	}
	bool only_literals;
	deflate_optimize_and_flush_block(c, os, input + block, end - block,
					 cache_end, block == 0, final, &only_literals);
}

/* Preview only needs the minimum fixed-code cost; the final parse still
 * uses the encoder's normal path and records its selected tokens. */
static u32 row_price(const struct libdeflate_compressor *c, u32 length,
			 const struct lz_match *end, u32 *cost)
{
	u32 literal_run = 0;
	cost[length] = 0;
	while (length) {
		const struct lz_match marker = *--end;
		const struct lz_match *first = end - marker.length;
		u32 *here = cost + --length;
		u32 best = c->p.n.costs.literal[marker.offset] + here[1];
		if (!marker.length) {
			literal_run++;
		} else {
			u32 lo = DEFLATE_MIN_MATCH_LEN;
			for (const struct lz_match *m = first; m != end; ++m) {
				u32 hi = m->length;
				/* Before a literal-only suffix, one longer match byte
				 * avoids >=8 bits and increases the fixed length price
				 * by at most two bits. The last length is cheapest. */
				if (hi <= literal_run + 1)
					lo = hi;
				u32 cheapest = UINT32_MAX;
				for (; lo <= hi; lo++) {
					u32 price = c->p.n.costs.length[lo] + here[lo];
					cheapest = MIN(cheapest, price);
				}
				u32 slot = c->p.n.offset_slot_full[m->offset];
				best = MIN(best, cheapest + c->p.n.costs.offset_slot[slot]);
			}
			literal_run = 0;
		}
		*here = best;
		end = first;
	}
	return cost[0];
}

static inline unsigned choose_row_filter(struct libdeflate_compressor *c, struct preview *v,
	const u8 *rows, u8 *input, size_t stride, size_t start, size_t stop, size_t end,
	const u32 hashes[2], struct lz_match *trial, u32 *suffix_cost, unsigned depth,
	unsigned margin_divisor, u32 *predicted_scores, u64 *refinements)
{
	unsigned prediction = 0;
	u32 prices[5];
	bool uncertain[5];
	for (unsigned f = 0; f < 5; f++) {
		memcpy(input + (end - stride), rows + f * stride, stride);
		u32 h[2] = {hashes[0], hashes[1]};
		size_t n = search_row(c, input, start, stop, end, h, trial, v,
				      MIN(depth, LOCAL_CHAIN));
		prices[f] = row_price(c, end - start, trial + n + (end - stop),
				     suffix_cost);
		uncertain[f] = v->uncertain;
	}
	if (depth > LOCAL_CHAIN) {
		u32 cheap[5];
		memcpy(cheap, prices, sizeof(cheap));
		u32 low = cheap[0];
		for (unsigned f = 1; f < 5; f++)
			low = MIN(low, cheap[f]);
		unsigned contenders = 0;
		u32 margin = (BIT_COST * 16 + 2 * stride) / margin_divisor;
		for (unsigned f = 0; f < 5; f++)
			contenders += cheap[f] - low <= margin;
		for (unsigned f = 0; f < 5; f++) {
			unsigned rank = 0;
			for (unsigned k = 0; k < 5; k++)
				rank += cheap[k] < cheap[f] || (cheap[k] == cheap[f] && k < f);
			bool discard = depth >= SCORE_MARGIN ?
				(depth == SCORE_MARGIN && cheap[f] - low > margin) :
				rank >= depth - FULL_SEARCH;
			if (discard) {
				prices[f] = UINT32_MAX;
				continue;
			}
			if (!uncertain[f] || (depth == SCORE_MARGIN && contenders == 1))
				continue;
			if (refinements)
				++*refinements;
			memcpy(input + (end - stride), rows + f * stride, stride);
			u32 h[2] = {hashes[0], hashes[1]};
			size_t n = search_row(c, input, start, stop, end, h, trial, v, FULL_SEARCH);
			prices[f] = row_price(c, end - start, trial + n + (end - stop),
					     suffix_cost);
		}
	}
	for (unsigned f = 0; f < 5; f++) {
		if (predicted_scores)
			predicted_scores[f] = prices[f];
		if (prices[f] < prices[prediction])
			prediction = f;
	}
	return prediction;
}
