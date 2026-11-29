/* Matchfinder search template. Copyright 2016 Eric Biggers.
 * Distributed under the MIT license in ../COPYING. */
/* Advance the binary tree matchfinder by one byte, optionally recording
 * matches.  @record_matches should be a compile-time constant.  */
static forceinline struct lz_match *
BT_ADVANCE(struct bt_matchfinder * const mf,
				const u8 * const in_base,
				const ptrdiff_t cur_pos,
				const u32 max_len,
				const u32 nice_len,
				const u32 max_search_depth,
				u32 * const next_hashes,
				struct lz_match *lz_matchptr,
				const bool record_matches BT_CONTEXT)
{
	const u8 *in_next = in_base + cur_pos;
	u32 depth_remaining = max_search_depth;
	const s32 cutoff = cur_pos - MATCHFINDER_WINDOW_SIZE;
	u32 next_hashseq;
	u32 hash3;
	u32 hash4;
	s32 cur_node;
#if BT_MATCHFINDER_HASH3_WAYS >= 2
	s32 cur_node_2;
#endif
	const u8 *matchptr;
	mf_pos_t *pending_lt_ptr, *pending_gt_ptr;
	u32 best_lt_len, best_gt_len;
	u32 len;
	u32 best_len = 3;

	STATIC_ASSERT(BT_MATCHFINDER_HASH3_WAYS >= 1 &&
		      BT_MATCHFINDER_HASH3_WAYS <= 2);

	next_hashseq = get_unaligned_le32(in_next + 1);

	hash3 = next_hashes[0];
	hash4 = next_hashes[1];

	next_hashes[0] = lz_hash(next_hashseq & 0xFFFFFF, BT_MATCHFINDER_HASH3_ORDER);
	next_hashes[1] = lz_hash(next_hashseq, BT_MATCHFINDER_HASH4_ORDER);
	prefetchw(&mf->hash3_tab[next_hashes[0]]);
	prefetchw(&mf->hash4_tab[next_hashes[1]]);

	cur_node = BT_LOAD(&mf->hash3_tab[hash3][0]);
	BT_STORE(&mf->hash3_tab[hash3][0], cur_pos);
#if BT_MATCHFINDER_HASH3_WAYS >= 2
	cur_node_2 = BT_LOAD(&mf->hash3_tab[hash3][1]);
	BT_STORE(&mf->hash3_tab[hash3][1], cur_node);
#endif
	if (record_matches && cur_node > cutoff) {
		u32 seq3 = load_u24_unaligned(in_next);
		if (seq3 == load_u24_unaligned(&in_base[cur_node])) {
			lz_matchptr->length = 3;
			lz_matchptr->offset = in_next - &in_base[cur_node];
			lz_matchptr++;
		}
	#if BT_MATCHFINDER_HASH3_WAYS >= 2
		else if (cur_node_2 > cutoff &&
			seq3 == load_u24_unaligned(&in_base[cur_node_2]))
		{
			lz_matchptr->length = 3;
			lz_matchptr->offset = in_next - &in_base[cur_node_2];
			lz_matchptr++;
		}
	#endif
	}

	cur_node = BT_LOAD(&mf->hash4_tab[hash4]);
	BT_STORE(&mf->hash4_tab[hash4], cur_pos);

	pending_lt_ptr = bt_left_child(mf, cur_pos);
	pending_gt_ptr = bt_right_child(mf, cur_pos);

	if (cur_node <= cutoff) {
		BT_STORE(pending_lt_ptr, MATCHFINDER_INITVAL);
		BT_STORE(pending_gt_ptr, MATCHFINDER_INITVAL);
		return lz_matchptr;
	}

	best_lt_len = 0;
	best_gt_len = 0;
	len = 0;

	for (;;) {
		matchptr = &in_base[cur_node];

		if (matchptr[len] == in_next[len]) {
			len = lz_extend(in_next, matchptr, len + 1, max_len);
			if (!record_matches || len > best_len) {
				if (record_matches) {
					best_len = len;
					lz_matchptr->length = len;
					lz_matchptr->offset = in_next - matchptr;
					lz_matchptr++;
				}
				if (len >= nice_len) {
					BT_STORE(pending_lt_ptr, BT_LOAD(bt_left_child(mf, cur_node)));
					BT_STORE(pending_gt_ptr, BT_LOAD(bt_right_child(mf, cur_node)));
					return lz_matchptr;
				}
			}
		}

		if (matchptr[len] < in_next[len]) {
			BT_STORE(pending_lt_ptr, cur_node);
			pending_lt_ptr = bt_right_child(mf, cur_node);
			cur_node = BT_LOAD(pending_lt_ptr);
			best_lt_len = len;
			if (best_gt_len < len)
				len = best_gt_len;
		} else {
			BT_STORE(pending_gt_ptr, cur_node);
			pending_gt_ptr = bt_left_child(mf, cur_node);
			cur_node = BT_LOAD(pending_gt_ptr);
			best_gt_len = len;
			if (best_lt_len < len)
				len = best_lt_len;
		}

		if (cur_node <= cutoff || !--depth_remaining) {
			BT_STORE(pending_lt_ptr, MATCHFINDER_INITVAL);
			BT_STORE(pending_gt_ptr, MATCHFINDER_INITVAL);
			return lz_matchptr;
		}
	}
}
