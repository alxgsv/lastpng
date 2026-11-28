# LastPNG

LastPNG is a Rust PNG encoder with five compression levels (1–5). Its benchmark measures encoding time and output size on a corpus of 4,079 PNG files. Level 1 selects Up or Sub, packs pairs of literal Huffman codes in a single lookup, and encodes zero runs with distance-one matches. Level 5 can use an indexed palette for grayscale scans with light margins. It compares filter choices on up to 64 KiB of scanlines before compressing with libdeflate's near-optimal parser at effort 10.

The [level 4 follow-up](bench/research/README.md#level-4-follow-up-on-november-28-2026) records the filter and pixel representation changes behind the current level 4 results.

## Full-corpus comparison

Level 2 tries palette reduction on RGB and RGBA images and can encode transparency with a color key. It scores row filters on up to two 64-byte windows and uses the level 1 DEFLATE backend, with a fixed-Huffman encoder for streams up to 512 bytes. Levels 3–5 use compressed filter probes, exact adaptive scoring, and final libdeflate efforts 5, 8 and 10 respectively. Level 4 compares the selected filters with all-None on up to 16 KiB of scanlines. Levels 4 and 5 can reorder an input 8-bit indexed palette and change RGB beneath zero alpha in RGBA8 images. Level 5 also considers reordering palettes generated during truecolor conversion. Alpha and visible color samples are preserved.

Snapshot from November 29, 2026, on an Apple M4 Pro, using four workers. Every listed preset has a verified result for every corpus file. Times are sums of per-file encoding times in seconds. File sizes are summed in decimal MB. For inputs with up to 2,000,000 packed pixel bytes, the benchmark keeps the faster of two encoding attempts and the output from that attempt. Larger inputs are measured once.

| Encoder | Preset | Encode (s) | PNG (MB) | Pareto frontier |
|---|---|---:|---:|:---:|
| **LastPNG** | 1 | 2.98 | 1279.69 | Yes |
| rust-png | fastest | 3.99 | 1418.88 |  |
| **LastPNG** | 2 | 6.33 | 1114.90 | Yes |
| rust-png | fast | 6.81 | 1167.27 |  |
| **LastPNG** | 3 | 26.72 | 837.55 | Yes |
| png-ng | 6 | 60.46 | 897.06 |  |
| **LastPNG** | 4 | 66.90 | 816.95 | Yes |
| rust-png | balanced | 92.70 | 903.84 |  |
| OxiPNG | 0 | 94.26 | 824.74 |  |
| rust-png | high | 239.67 | 893.23 |  |
| png-ng | 9 | 261.66 | 886.67 |  |
| **LastPNG** | 5 | 275.09 | 777.25 | Yes |
| OxiPNG | 1 | 385.89 | 771.33 | Yes |
| OxiPNG | 2 | 808.46 | 765.07 | Yes |

The frontier includes all five LastPNG levels and OxiPNG 1 and 2. LastPNG 4 is faster and smaller than OxiPNG 0 in aggregate. The shortlist omits png-ng 1 and png-zlib 1, 6 and 9.

## LastPNG against each retained reference

Pairs use identical corpus paths. The last column counts files where LastPNG wins strictly on both encoding time and complete PNG size, using the original nanoseconds and bytes before rounding. Ties contribute zero.

| LastPNG level | Reference | Time, LastPNG / reference (s) | Size, LastPNG / reference (MB) | Files won on both metrics (of 4,079) |
|---|---|---:|---:|---:|
| 1 | rust-png fastest | 2.98 / 3.99 | 1279.69 / 1418.88 | 1536 |
| 1 | rust-png fast | 2.98 / 6.81 | 1279.69 / 1167.27 | 1104 |
| 1 | png-ng 6 | 2.98 / 60.46 | 1279.69 / 897.06 | 990 |
| 1 | rust-png balanced | 2.98 / 92.70 | 1279.69 / 903.84 | 1009 |
| 1 | OxiPNG 0 | 2.98 / 94.26 | 1279.69 / 824.74 | 0 |
| 1 | rust-png high | 2.98 / 239.67 | 1279.69 / 893.23 | 880 |
| 1 | png-ng 9 | 2.98 / 261.66 | 1279.69 / 886.67 | 428 |
| 1 | OxiPNG 1 | 2.98 / 385.89 | 1279.69 / 771.33 | 0 |
| 1 | OxiPNG 2 | 2.98 / 808.46 | 1279.69 / 765.07 | 0 |
| 2 | rust-png fastest | 6.33 / 3.99 | 1114.90 / 1418.88 | 860 |
| 2 | rust-png fast | 6.33 / 6.81 | 1114.90 / 1167.27 | 1245 |
| 2 | png-ng 6 | 6.33 / 60.46 | 1114.90 / 897.06 | 1297 |
| 2 | rust-png balanced | 6.33 / 92.70 | 1114.90 / 903.84 | 1325 |
| 2 | OxiPNG 0 | 6.33 / 94.26 | 1114.90 / 824.74 | 91 |
| 2 | rust-png high | 6.33 / 239.67 | 1114.90 / 893.23 | 1228 |
| 2 | png-ng 9 | 6.33 / 261.66 | 1114.90 / 886.67 | 733 |
| 2 | OxiPNG 1 | 6.33 / 385.89 | 1114.90 / 771.33 | 20 |
| 2 | OxiPNG 2 | 6.33 / 808.46 | 1114.90 / 765.07 | 12 |
| 3 | rust-png fastest | 26.72 / 3.99 | 837.55 / 1418.88 | 0 |
| 3 | rust-png fast | 26.72 / 6.81 | 837.55 / 1167.27 | 1 |
| 3 | png-ng 6 | 26.72 / 60.46 | 837.55 / 897.06 | 3135 |
| 3 | rust-png balanced | 26.72 / 92.70 | 837.55 / 903.84 | 3334 |
| 3 | OxiPNG 0 | 26.72 / 94.26 | 837.55 / 824.74 | 1140 |
| 3 | rust-png high | 26.72 / 239.67 | 837.55 / 893.23 | 3303 |
| 3 | png-ng 9 | 26.72 / 261.66 | 837.55 / 886.67 | 3067 |
| 3 | OxiPNG 1 | 26.72 / 385.89 | 837.55 / 771.33 | 74 |
| 3 | OxiPNG 2 | 26.72 / 808.46 | 837.55 / 765.07 | 23 |
| 4 | rust-png fastest | 66.90 / 3.99 | 816.95 / 1418.88 | 0 |
| 4 | rust-png fast | 66.90 / 6.81 | 816.95 / 1167.27 | 0 |
| 4 | png-ng 6 | 66.90 / 60.46 | 816.95 / 897.06 | 2069 |
| 4 | rust-png balanced | 66.90 / 92.70 | 816.95 / 903.84 | 2367 |
| 4 | OxiPNG 0 | 66.90 / 94.26 | 816.95 / 824.74 | 1859 |
| 4 | rust-png high | 66.90 / 239.67 | 816.95 / 893.23 | 3572 |
| 4 | png-ng 9 | 66.90 / 261.66 | 816.95 / 886.67 | 3263 |
| 4 | OxiPNG 1 | 66.90 / 385.89 | 816.95 / 771.33 | 172 |
| 4 | OxiPNG 2 | 66.90 / 808.46 | 816.95 / 765.07 | 45 |
| 5 | rust-png fastest | 275.09 / 3.99 | 777.25 / 1418.88 | 0 |
| 5 | rust-png fast | 275.09 / 6.81 | 777.25 / 1167.27 | 0 |
| 5 | png-ng 6 | 275.09 / 60.46 | 777.25 / 897.06 | 71 |
| 5 | rust-png balanced | 275.09 / 92.70 | 777.25 / 903.84 | 395 |
| 5 | OxiPNG 0 | 275.09 / 94.26 | 777.25 / 824.74 | 802 |
| 5 | rust-png high | 275.09 / 239.67 | 777.25 / 893.23 | 1478 |
| 5 | png-ng 9 | 275.09 / 261.66 | 777.25 / 886.67 | 2011 |
| 5 | OxiPNG 1 | 275.09 / 385.89 | 777.25 / 771.33 | 2265 |
| 5 | OxiPNG 2 | 275.09 / 808.46 | 777.25 / 765.07 | 686 |

[Benchmark commands and timing boundaries](bench/README.md) · [Measurement database](bench/full-arm64.sqlite)
