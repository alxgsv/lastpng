#ifndef LIB_ARM_DEFLATE_PRICE_PATHS_IMPL_H
#define LIB_ARM_DEFLATE_PRICE_PATHS_IMPL_H

#include "cpu_features.h"

#if HAVE_NEON_NATIVE
static forceinline struct deflate_match_cost
deflate_price_matches_neon(const u32 *length_costs,
			 const struct deflate_optimum_node *node,
			 u32 end, u32 offset_cost, struct deflate_match_cost best)
{
	u32 len = best.next_length;

	STATIC_ASSERT(sizeof(struct deflate_optimum_node) == 2 * sizeof(u32));
	if (len + 7 <= end) {
		uint32x4_t costs_min = vdupq_n_u32(best.cost);
		uint32x4_t lengths_min = vdupq_n_u32(UINT32_MAX);
		uint32x4_t lengths = {len, len + 1, len + 2, len + 3};

		do {
			uint32x4_t costs = vaddq_u32(vld1q_u32(length_costs + len),
				vld2q_u32((const u32 *)(node + len)).val[0]);
			costs = vaddq_u32(costs, vdupq_n_u32(offset_cost));
			/* Strict comparison keeps the earliest length on ties. */
			uint32x4_t better = vcltq_u32(costs, costs_min);
			lengths_min = vbslq_u32(better, lengths, lengths_min);
			costs_min = vminq_u32(costs_min, costs);
			lengths = vaddq_u32(lengths, vdupq_n_u32(4));
			len += 4;
		} while (len + 3 <= end);
		u32 cost = vminvq_u32(costs_min);
		if (cost < best.cost) {
			best.cost = cost;
			best.length = vminvq_u32(vbslq_u32(
				vceqq_u32(costs_min, vdupq_n_u32(cost)),
				lengths_min, vdupq_n_u32(UINT32_MAX)));
		}
	}
	best.next_length = len;
	return best;
}

#define PRICE_PATHS deflate_price_paths_neon
#define PRICE_MATCHES deflate_price_matches_neon
#define ATTRIBUTES
#include "../deflate_price_paths_template.h"
#define DEFAULT_PRICE_PATHS deflate_price_paths_neon
#endif

#endif /* LIB_ARM_DEFLATE_PRICE_PATHS_IMPL_H */
