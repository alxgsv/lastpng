/* Counterfactual labels use the historical row-bounded effort-11 parser. */
#include "../../native/row_deflate.c"

void row11_filters(const u8 *pixels, size_t bytes, size_t height, size_t bpp,
                   u8 *out) {
  for (size_t y = 0; y < height; y++, pixels += bytes) {
    for (unsigned f = 0; f < 5; f++) {
      u8 *dst = out + f * (bytes + 1);
      dst[0] = f;
      for (size_t x = 0; x < bytes; x++) {
        int a = x >= bpp ? pixels[x - bpp] : 0;
        int b = y ? (pixels - bytes)[x] : 0;
        int c = y && x >= bpp ? (pixels - bytes)[x - bpp] : 0;
        int p = a + b - c;
        int da = abs(p - a), db = abs(p - b), dc = abs(p - c);
        int paeth = da <= db && da <= dc ? a : db <= dc ? b : c;
        int pred[] = {0, a, b, (a + b) / 2, paeth};
        u8 v = pixels[x] - pred[f];
        dst[x + 1] = v;
      }
    }
    out += 5 * (bytes + 1);
  }
}

static forceinline size_t search_row(struct libdeflate_compressor *c, u8 *input,
                                     size_t start, size_t stop, size_t end,
                                     u32 hashes[2], struct lz_match *cache) {
  struct lz_match *next = cache;
  size_t skip_until = start;
  for (size_t p = start; p < stop; p++) {
    size_t pos = p % MATCHFINDER_WINDOW_SIZE;
    const u8 *base = input + (p - pos);
    if (!pos && p)
      bt_matchfinder_slide_window(&c->p.n.bt_mf);
    u32 limit = MIN(end - p, DEFLATE_MAX_MATCH_LEN);
    u32 nice = MIN(limit, c->nice_match_length);
    struct lz_match *first = next;
    if (limit >= BT_MATCHFINDER_REQUIRED_NBYTES) {
      if (p < skip_until) {
        bt_matchfinder_skip_byte(&c->p.n.bt_mf, base, pos, nice,
                                 c->max_search_depth, hashes);
      } else {
        next = bt_matchfinder_get_matches(&c->p.n.bt_mf, base, pos, limit, nice,
                                          c->max_search_depth, hashes, next);
        if (next > first && next[-1].length >= nice)
          skip_until = p + next[-1].length;
      }
      /* A truncated comparison cannot establish ordering beyond
       * the current row. Do not inherit subtrees on a short key. */
      if (nice < c->nice_match_length) {
        mf_pos_t *left = bt_left_child(&c->p.n.bt_mf, pos);
        mf_pos_t *right = bt_right_child(&c->p.n.bt_mf, pos);
        *left = *right = MATCHFINDER_INITVAL;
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
static void flush_rows(struct libdeflate_compressor *c,
                       struct deflate_output_bitstream *os, const u8 *input,
                       size_t block, size_t end, size_t stride, size_t used,
                       bool final) {
  struct lz_match *cache_end = c->p.n.match_cache + used;
  struct lz_match *next = cache_end;
  for (size_t p = end; p-- > block;) {
    unsigned n = (--next)->length;
    if (n) {
      struct lz_match *m = next - 1;
      size_t limit = MIN(end - p, DEFLATE_MAX_MATCH_LEN);
      if (m->length < limit && (p + m->length) % stride == 0)
        m->length =
            lz_extend(input + p, input + (p - m->offset), m->length, limit);
    }
    next -= n;
  }
  bool only_literals;
  deflate_optimize_and_flush_block(c, os, input + block, end - block, cache_end,
                                   block == 0, final, &only_literals);
}

enum { STATIC = 39, D = 47, HIDDEN = 24 };
static _Thread_local const float *training_noise;
static _Thread_local const float *extra_features;
static _Thread_local unsigned extra_count, extra_stride;
void live_extra_features(const float *features, unsigned count,
                         unsigned stride) {
  extra_features = features;
  extra_count = count;
  extra_stride = stride;
}
void live_training_noise(const float *noise) { training_noise = noise; }
static _Thread_local struct {
  const float *image, *net;
  float *trace;
  size_t forced;
  unsigned action, last, run;

} model;

static unsigned live_choose(const struct bt_matchfinder *tree, const u8 *input,
                            const u8 *rows, size_t y, size_t stride,
                            size_t start, size_t block, size_t used) {
  unsigned winner = 0;
  float best = 1e30f;
  size_t offset = y * stride;
  int base = start ? (start - 1) & ~(MATCHFINDER_WINDOW_SIZE - 1) : 0;
  for (unsigned f = 0; f < 5; f++) {
    float x[D] = {0};
    memcpy(x, model.image + (5 * y + f) * STATIC, STATIC * sizeof(float));
    {
      const u8 *row = rows + f * stride;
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
          while (n < 16 && k + n < stride && at[j] + n < offset &&
                 input[at[j] + n] == row[k + n])
            n++;
          longest = MAX(longest, n);
        }
        x[STATIC] += (longest >= 3) / 8.f;
        x[STATIC + 1] += (longest >= 4) / 8.f;
        x[STATIC + 2] += longest / 128.f;
      }
      x[STATIC + 3] = (start - block) / (float)SOFT_MAX_BLOCK_LENGTH;
      x[STATIC + 4] = used / (float)MATCH_CACHE_LENGTH;
      x[STATIC + 5] = MIN(offset, 32768) / 32768.f;
      x[STATIC + 6] = y && model.last == f;
      x[STATIC + 7] = x[STATIC + 6] * MIN(model.run, 32) / 32.f;
    }
    if (model.trace)
      memcpy(model.trace + (y * 5 + f) * D, x, sizeof(x));
    float score = x[23]; /* Initial policy uses sampled absolute residual. */
    if (model.net) {
      const float *w = model.net, *bias = w + (D + extra_count) * HIDDEN,
                  *out = bias + HIDDEN;
      for (unsigned j = 0; j < HIDDEN; j++) {
        float h = bias[j];
        for (unsigned i = 0; i < D; i++)
          h += x[i] * w[i * HIDDEN + j];
        for (unsigned i = 0; i < extra_count; i++)
          h += extra_features[(5 * y + f) * extra_stride + i] *
               w[(D + i) * HIDDEN + j];
        score += MAX(h, 0) * out[j];
      }
    }
    if (training_noise)
      score += training_noise[5 * y + f];
    if (score < best) {
      best = score;
      winner = f;
    }
  }
  if (y == model.forced)
    winner = model.action;
  model.run = y && model.last == winner ? model.run + 1 : 1;
  model.last = winner;
  return winner;
}

size_t live_encode(const u8 *rows, size_t stride, size_t height,
                   const float *image, const float *weights, size_t forced,
                   unsigned action, float *trace, u8 *chosen, u8 *out,
                   size_t capacity) {
  if (!height || !stride || stride > 8192 || height > INT32_MAX / (5 * stride))
    return 0;
  model.image = image;
  model.net = weights;
  model.trace = trace;
  model.forced = forced;
  model.action = action;
  model.run = 0;
  struct libdeflate_compressor *c = libdeflate_alloc_compressor(11);
  u8 *input = malloc(height * stride);
  struct lz_match *trial =
      malloc((stride + 4) * (DEFLATE_MAX_MATCH_LEN + 1) * sizeof(*trial));
  size_t result = 0;
  if (!c || !input || !trial)
    goto done;
  struct deflate_output_bitstream os = {.next = out, .end = out + capacity};
  bt_matchfinder_init(&c->p.n.bt_mf);
  deflate_near_optimal_init_stats(c);
  u32 hashes[2] = {0};
  deflate_set_costs_from_codes(c, &c->static_codes.lens);
  size_t start = 0, block = 0, used = 0;
  for (size_t y = 0; y < height; y++, rows += 5 * stride) {
    size_t end = (y + 1) * stride;
    size_t stop = y + 1 == height ? end : end - MIN(end, 4);
    chosen[y] =
        live_choose(&c->p.n.bt_mf, input, rows, y, stride, start, block, used);
    memcpy(input + y * stride, rows + chosen[y] * stride, stride);
    size_t kept = search_row(c, input, start, stop, end, hashes, trial);
    if (kept > MATCH_CACHE_LENGTH)
      goto done;
    if (stop - block > SOFT_MAX_BLOCK_LENGTH ||
        used + kept > MATCH_CACHE_LENGTH) {
      flush_rows(c, &os, input, block, start, stride, used, false);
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
  flush_rows(c, &os, input, block, start, stride, used, true);
  if (!os.overflow && (!os.bitcount || os.next < os.end)) {
    if (os.bitcount)
      *os.next++ = os.bitbuf;
    result = os.next - out;
  }
done:
  libdeflate_free_compressor(c);
  free(trial);
  free(input);
  return result;
}

static int ilog(unsigned n) {
  if (!n)
    return 0;
  unsigned k = 31 - __builtin_clz(n);
  return n * k + 2 * (n - (1u << k));
}

void full_row_scores(const uint8_t *planes, int height, int stride,
                     int *scores) {
  unsigned *counts = calloc(65536, sizeof(*counts));
  uint16_t *keys = malloc(stride * sizeof(*keys));
  for (int i = 0; i < height * 5; i++) {
    const uint8_t *r = planes + (size_t)i * stride;
    unsigned hist[256] = {0};
    int distinct = 0, entropy = 0, bigent = 0;
    for (int x = 0; x < stride; x++) {
      hist[r[x]]++;
      if (x) {
        unsigned key = r[x - 1] * 256u + r[x];
        if (!counts[key]++)
          keys[distinct++] = key;
      }
    }
    for (int k = 0; k < 256; k++)
      entropy += ilog(hist[k]);
    for (int k = 0; k < distinct; k++) {
      bigent += ilog(counts[keys[k]]);
      counts[keys[k]] = 0;
    }
    scores[3 * i] = entropy;
    scores[3 * i + 1] = -distinct;
    scores[3 * i + 2] = bigent;
  }
  free(keys);
  free(counts);
}
