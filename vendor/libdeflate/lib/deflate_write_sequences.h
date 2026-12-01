/* Included twice to specialize the sequence loop without a per-match mode check. */
const struct deflate_sequence *seq;

for (seq = sequences; ; seq++) {
	u32 litrunlen = seq->litrunlen_and_length & SEQ_LITRUNLEN_MASK;
	u32 length = seq->litrunlen_and_length >> SEQ_LENGTH_SHIFT;
	unsigned lit;

	/* Output a run of literals. */
	if (CAN_BUFFER(4 * MAX_LITLEN_CODEWORD_LEN)) {
		for (; litrunlen >= 4; litrunlen -= 4) {
			lit = *in_next++;
			ADD_BITS(codes->codewords.litlen[lit], codes->lens.litlen[lit]);
			lit = *in_next++;
			ADD_BITS(codes->codewords.litlen[lit], codes->lens.litlen[lit]);
			lit = *in_next++;
			ADD_BITS(codes->codewords.litlen[lit], codes->lens.litlen[lit]);
			lit = *in_next++;
			ADD_BITS(codes->codewords.litlen[lit], codes->lens.litlen[lit]);
			FLUSH_BITS();
		}
		if (litrunlen-- != 0) {
			lit = *in_next++;
			ADD_BITS(codes->codewords.litlen[lit], codes->lens.litlen[lit]);
			if (litrunlen-- != 0) {
				lit = *in_next++;
				ADD_BITS(codes->codewords.litlen[lit], codes->lens.litlen[lit]);
				if (litrunlen-- != 0) {
					lit = *in_next++;
					ADD_BITS(codes->codewords.litlen[lit], codes->lens.litlen[lit]);
				}
			}
			FLUSH_BITS();
		}
	} else {
		while (litrunlen--) {
			lit = *in_next++;
			ADD_BITS(codes->codewords.litlen[lit], codes->lens.litlen[lit]);
			FLUSH_BITS();
		}
	}

	if (length == 0) { /* Last sequence? */
		ASSERT(in_next == in_end);
		break;
	}

#ifdef REPLACE_MATCHES_WITH_LITERALS
	/* Keep the chosen tree, but use literals when cheaper. */
	unsigned saved = deflate_match_literal_savings(codes, in_next, length,
						      seq->offset_slot, min_literal_bits);

	if (saved != 0) {
		best_cost -= saved;
		for (u32 i = 0; i < length; i++) {
			lit = *in_next++;
			ADD_BITS(codes->codewords.litlen[lit], codes->lens.litlen[lit]);
			FLUSH_BITS();
		}
		continue;
	}
#endif

	/* Output a match. */
	WRITE_MATCH(c, codes, length, seq->offset, seq->offset_slot);
	in_next += length;
}
