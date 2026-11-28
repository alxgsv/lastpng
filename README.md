# LastPNG

LastPNG is a Rust PNG encoder with five compression levels (1–5). Its benchmark measures encoding time and output size on a corpus of 4,079 PNG files. Level 1 selects Up or Sub, packs pairs of literal Huffman codes in a single lookup, and encodes zero runs with distance-one matches. Level 5 uses the same pixel representation and row filters as level 4, with libdeflate's near-optimal parser at effort 10.

The [level 4 follow-up](bench/research/README.md#level-4-follow-up-on-november-28-2026) records the filter and pixel representation changes behind the current level 4 results.

## Full-corpus comparison

Level 2 tries palette reduction on RGB and RGBA images and can encode transparency with a color key. It scores row filters on up to two 64-byte windows and uses the level 1 DEFLATE backend, with a fixed-Huffman encoder for streams up to 512 bytes. Levels 3–5 use compressed filter probes, exact adaptive scoring, and final libdeflate efforts 5, 8 and 10 respectively.

Snapshot from November 29, 2026, on an Apple M4 Pro, using four workers. Every listed preset has a verified result for every corpus file. Times are sums of per-file encoding times in seconds. File sizes are summed in decimal MB. For inputs with up to 2,000,000 packed pixel bytes, the benchmark keeps the faster of two encoding attempts and the output from that attempt. Larger inputs are measured once.

| Encoder | Preset | Encode (s) | PNG (MB) | Pareto frontier |
|---|---|---:|---:|:---:|
| **LastPNG** | 1 | 2.98 | 1279.69 | Yes |
| rust-png | fastest | 3.99 | 1418.88 |  |
| **LastPNG** | 2 | 6.33 | 1114.90 | Yes |
| rust-png | fast | 6.81 | 1167.27 |  |
| **LastPNG** | 3 | 29.68 | 839.44 | Yes |
| png-ng | 6 | 60.46 | 897.06 |  |
| **LastPNG** | 4 | 74.98 | 821.10 | Yes |
| rust-png | balanced | 92.70 | 903.84 |  |
| OxiPNG | 0 | 94.26 | 824.74 |  |
| rust-png | high | 239.67 | 893.23 |  |
| png-ng | 9 | 261.66 | 886.67 |  |
| **LastPNG** | 5 | 284.59 | 787.25 | Yes |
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
| 3 | rust-png fastest | 29.68 / 3.99 | 839.44 / 1418.88 | 0 |
| 3 | rust-png fast | 29.68 / 6.81 | 839.44 / 1167.27 | 1 |
| 3 | png-ng 6 | 29.68 / 60.46 | 839.44 / 897.06 | 3009 |
| 3 | rust-png balanced | 29.68 / 92.70 | 839.44 / 903.84 | 3161 |
| 3 | OxiPNG 0 | 29.68 / 94.26 | 839.44 / 824.74 | 396 |
| 3 | rust-png high | 29.68 / 239.67 | 839.44 / 893.23 | 3177 |
| 3 | png-ng 9 | 29.68 / 261.66 | 839.44 / 886.67 | 2996 |
| 3 | OxiPNG 1 | 29.68 / 385.89 | 839.44 / 771.33 | 43 |
| 3 | OxiPNG 2 | 29.68 / 808.46 | 839.44 / 765.07 | 10 |
| 4 | rust-png fastest | 74.98 / 3.99 | 821.10 / 1418.88 | 0 |
| 4 | rust-png fast | 74.98 / 6.81 | 821.10 / 1167.27 | 0 |
| 4 | png-ng 6 | 74.98 / 60.46 | 821.10 / 897.06 | 1707 |
| 4 | rust-png balanced | 74.98 / 92.70 | 821.10 / 903.84 | 2182 |
| 4 | OxiPNG 0 | 74.98 / 94.26 | 821.10 / 824.74 | 1341 |
| 4 | rust-png high | 74.98 / 239.67 | 821.10 / 893.23 | 3570 |
| 4 | png-ng 9 | 74.98 / 261.66 | 821.10 / 886.67 | 3133 |
| 4 | OxiPNG 1 | 74.98 / 385.89 | 821.10 / 771.33 | 103 |
| 4 | OxiPNG 2 | 74.98 / 808.46 | 821.10 / 765.07 | 31 |
| 5 | rust-png fastest | 284.59 / 3.99 | 787.25 / 1418.88 | 0 |
| 5 | rust-png fast | 284.59 / 6.81 | 787.25 / 1167.27 | 0 |
| 5 | png-ng 6 | 284.59 / 60.46 | 787.25 / 897.06 | 58 |
| 5 | rust-png balanced | 284.59 / 92.70 | 787.25 / 903.84 | 409 |
| 5 | OxiPNG 0 | 284.59 / 94.26 | 787.25 / 824.74 | 640 |
| 5 | rust-png high | 284.59 / 239.67 | 787.25 / 893.23 | 1413 |
| 5 | png-ng 9 | 284.59 / 261.66 | 787.25 / 886.67 | 1817 |
| 5 | OxiPNG 1 | 284.59 / 385.89 | 787.25 / 771.33 | 1440 |
| 5 | OxiPNG 2 | 284.59 / 808.46 | 787.25 / 765.07 | 488 |

[Benchmark commands and timing boundaries](bench/README.md) · [Measurement database](bench/full-arm64.sqlite)
