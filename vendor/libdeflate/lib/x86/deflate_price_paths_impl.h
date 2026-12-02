#ifndef LIB_X86_DEFLATE_PRICE_PATHS_IMPL_H
#define LIB_X86_DEFLATE_PRICE_PATHS_IMPL_H

#include "cpu_features.h"

#if defined(__GNUC__) || defined(__clang__) || defined(_MSC_VER)
static forceinline _target_attribute("sse4.1") u32
reduce_path_cost_sse41(__m128i v)
{
	v = _mm_min_epu32(v, _mm_shuffle_epi32(v, _MM_SHUFFLE(1, 0, 3, 2)));
	v = _mm_min_epu32(v, _mm_shuffle_epi32(v, _MM_SHUFFLE(2, 3, 0, 1)));
	return _mm_cvtsi128_si32(v);
}

static forceinline _target_attribute("sse4.1") struct deflate_match_cost
deflate_price_matches_sse41(const u32 *length_costs,
			  const struct deflate_optimum_node *node,
			  u32 end, u32 offset_cost, struct deflate_match_cost best)
{
	u32 len = best.next_length;

	STATIC_ASSERT(sizeof(struct deflate_optimum_node) == 2 * sizeof(u32));
	if (len + 7 <= end) {
		__m128i costs_min = _mm_set1_epi32(best.cost);
		__m128i lengths_min = _mm_set1_epi32(UINT32_MAX);
		__m128i lengths = _mm_setr_epi32(len, len + 1, len + 2, len + 3);

		do {
			__m128 a = _mm_castsi128_ps(_mm_loadu_si128((const void *)(node + len)));
			__m128 b = _mm_castsi128_ps(_mm_loadu_si128((const void *)(node + len + 2)));
			__m128i tails = _mm_castps_si128(_mm_shuffle_ps(a, b, _MM_SHUFFLE(2, 0, 2, 0)));
			__m128i costs = _mm_add_epi32(
				_mm_loadu_si128((const void *)(length_costs + len)), tails);
			costs = _mm_add_epi32(costs, _mm_set1_epi32(offset_cost));
			__m128i next = _mm_min_epu32(costs_min, costs);
			/* Equal costs keep the earliest length in each lane. */
			lengths_min = _mm_blendv_epi8(lengths, lengths_min,
						    _mm_cmpeq_epi32(next, costs_min));
			costs_min = next;
			lengths = _mm_add_epi32(lengths, _mm_set1_epi32(4));
			len += 4;
		} while (len + 3 <= end);
		u32 cost = reduce_path_cost_sse41(costs_min);
		if (cost < best.cost) {
			best.cost = cost;
			best.length = reduce_path_cost_sse41(_mm_blendv_epi8(
				_mm_set1_epi32(UINT32_MAX), lengths_min,
				_mm_cmpeq_epi32(costs_min, _mm_set1_epi32(cost))));
		}
	}
	best.next_length = len;
	return best;
}

#define PRICE_PATHS deflate_price_paths_sse41
#define PRICE_MATCHES deflate_price_matches_sse41
#define ATTRIBUTES _target_attribute("sse4.1")
#include "../deflate_price_paths_template.h"

static inline deflate_price_paths_func_t
arch_select_price_paths_func(void)
{
	if (HAVE_SSE4_1(get_x86_cpu_features()))
		return deflate_price_paths_sse41;
	return NULL;
}
#define arch_select_price_paths_func arch_select_price_paths_func
#endif

#endif /* LIB_X86_DEFLATE_PRICE_PATHS_IMPL_H */
