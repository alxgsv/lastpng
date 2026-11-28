# LastPNG compression levels 3–5

These compression sources come from libdeflate-sys 1.26.1. The upstream license is in COPYING. Levels 3 and 5 pass the filtered scanline length to their parsers. After the match finder reaches its nice-length threshold, an exact match at that distance can extend the longest known match. The level 3 lazy parser also prices the distance change. Distances above 32,768 bytes disable the probe.

At level 4 the lazy2 parser samples 16 eligible second lookaheads. If at most one improves the parse, it skips the next 127 eligible second lookaheads, using the one-lookahead path to maintain the hash chain, then samples again. Primary search depth and DEFLATE block boundaries remain under the ordinary parser rules.

Filter selection reuses one private effort-2 compressor across the sampled bands. It counts the exact bits for the winning block type, including alignment, and adds the zlib framing length. Cargo also builds the vendored Adler-32 implementation and its CPU feature detection under private symbols. The benchmark links its own upstream libdeflate separately.
