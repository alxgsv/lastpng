# LastPNG level 5 compressor

These compression sources come from libdeflate-sys 1.26.1. The upstream license is in COPYING. The change in lib/deflate_compress.c passes the filtered scanline length to the near-optimal parser. After the match finder reaches its nice-length threshold, an exact match at that distance can extend the longest known match. Distances above 32,768 bytes disable the probe.

Cargo builds native/row_deflate.c with private compressor symbols. The wrapper uses the public Adler-32 routine from the regular libdeflate dependency.
