# LastPNG

LastPNG is a Rust PNG encoder with five compression levels. Its benchmark measures encoding time and output size on a corpus of 4,079 PNG files. Level 5 uses the same pixel representation and row filters as level 4, with libdeflate's near-optimal parser at effort 10.

The [level 4 follow-up](bench/research/README.md#level-4-follow-up-on-november-28-2026) records the filter and pixel representation changes behind the current level 4 results.

## Full-corpus comparison

Snapshot from November 28, 2026, on an Apple M4 Pro, using four workers. Every listed preset has a verified result for every corpus file. Times are sums of per-file encoding times in seconds. File sizes are summed in decimal MB. For inputs with up to 2,000,000 packed pixel bytes, the benchmark keeps the faster of two encoding attempts and the output from that attempt. Larger inputs are measured once.

| Encoder | Preset | Encode (s) | PNG (MB) | Pareto frontier |
|---|---|---:|---:|:---:|
| rust-png | fastest | 3.99 | 1418.88 | Yes |
| **LastPNG** | 1 | 4.47 | 1261.81 | Yes |
| rust-png | fast | 6.81 | 1167.27 | Yes |
| **LastPNG** | 2 | 19.12 | 927.81 | Yes |
| **LastPNG** | 3 | 31.23 | 865.52 | Yes |
| png-ng | 6 | 60.46 | 897.06 |  |
| **LastPNG** | 4 | 74.52 | 821.10 | Yes |
| rust-png | balanced | 92.70 | 903.84 |  |
| OxiPNG | 0 | 94.26 | 824.74 |  |
| rust-png | high | 239.67 | 893.23 |  |
| png-ng | 9 | 261.66 | 886.67 |  |
| **LastPNG** | 5 | 283.82 | 788.31 | Yes |
| OxiPNG | 1 | 385.89 | 771.33 | Yes |
| OxiPNG | 2 | 808.46 | 765.07 | Yes |

The frontier includes rust-png fastest and fast, all five LastPNG levels, and OxiPNG 1 and 2. LastPNG 4 is faster and smaller than OxiPNG 0 in aggregate. The shortlist omits png-ng 1 and png-zlib 1, 6 and 9.

## LastPNG against each retained reference

Pairs use identical corpus paths. The last column counts files where LastPNG wins strictly on both encoding time and complete PNG size, using the original nanoseconds and bytes before rounding. Ties contribute zero.

| LastPNG level | Reference | Time, LastPNG / reference (s) | Size, LastPNG / reference (MB) | Files won on both metrics (of 4,079) |
|---|---|---:|---:|---:|
| 1 | rust-png fastest | 4.47 / 3.99 | 1261.81 / 1418.88 | 1047 |
| 1 | rust-png fast | 4.47 / 6.81 | 1261.81 / 1167.27 | 1098 |
| 1 | png-ng 6 | 4.47 / 60.46 | 1261.81 / 897.06 | 1047 |
| 1 | rust-png balanced | 4.47 / 92.70 | 1261.81 / 903.84 | 1064 |
| 1 | OxiPNG 0 | 4.47 / 94.26 | 1261.81 / 824.74 | 12 |
| 1 | rust-png high | 4.47 / 239.67 | 1261.81 / 893.23 | 940 |
| 1 | png-ng 9 | 4.47 / 261.66 | 1261.81 / 886.67 | 592 |
| 1 | OxiPNG 1 | 4.47 / 385.89 | 1261.81 / 771.33 | 19 |
| 1 | OxiPNG 2 | 4.47 / 808.46 | 1261.81 / 765.07 | 10 |
| 2 | rust-png fastest | 19.12 / 3.99 | 927.81 / 1418.88 | 0 |
| 2 | rust-png fast | 19.12 / 6.81 | 927.81 / 1167.27 | 4 |
| 2 | png-ng 6 | 19.12 / 60.46 | 927.81 / 897.06 | 1582 |
| 2 | rust-png balanced | 19.12 / 92.70 | 927.81 / 903.84 | 1679 |
| 2 | OxiPNG 0 | 19.12 / 94.26 | 927.81 / 824.74 | 1 |
| 2 | rust-png high | 19.12 / 239.67 | 927.81 / 893.23 | 1616 |
| 2 | png-ng 9 | 19.12 / 261.66 | 927.81 / 886.67 | 1587 |
| 2 | OxiPNG 1 | 19.12 / 385.89 | 927.81 / 771.33 | 10 |
| 2 | OxiPNG 2 | 19.12 / 808.46 | 927.81 / 765.07 | 1 |
| 3 | rust-png fastest | 31.23 / 3.99 | 865.52 / 1418.88 | 0 |
| 3 | rust-png fast | 31.23 / 6.81 | 865.52 / 1167.27 | 1 |
| 3 | png-ng 6 | 31.23 / 60.46 | 865.52 / 897.06 | 2103 |
| 3 | rust-png balanced | 31.23 / 92.70 | 865.52 / 903.84 | 2248 |
| 3 | OxiPNG 0 | 31.23 / 94.26 | 865.52 / 824.74 | 207 |
| 3 | rust-png high | 31.23 / 239.67 | 865.52 / 893.23 | 2187 |
| 3 | png-ng 9 | 31.23 / 261.66 | 865.52 / 886.67 | 1998 |
| 3 | OxiPNG 1 | 31.23 / 385.89 | 865.52 / 771.33 | 31 |
| 3 | OxiPNG 2 | 31.23 / 808.46 | 865.52 / 765.07 | 9 |
| 4 | rust-png fastest | 74.52 / 3.99 | 821.10 / 1418.88 | 0 |
| 4 | rust-png fast | 74.52 / 6.81 | 821.10 / 1167.27 | 0 |
| 4 | png-ng 6 | 74.52 / 60.46 | 821.10 / 897.06 | 1756 |
| 4 | rust-png balanced | 74.52 / 92.70 | 821.10 / 903.84 | 2214 |
| 4 | OxiPNG 0 | 74.52 / 94.26 | 821.10 / 824.74 | 1350 |
| 4 | rust-png high | 74.52 / 239.67 | 821.10 / 893.23 | 3582 |
| 4 | png-ng 9 | 74.52 / 261.66 | 821.10 / 886.67 | 3135 |
| 4 | OxiPNG 1 | 74.52 / 385.89 | 821.10 / 771.33 | 103 |
| 4 | OxiPNG 2 | 74.52 / 808.46 | 821.10 / 765.07 | 31 |
| 5 | rust-png fastest | 283.82 / 3.99 | 788.31 / 1418.88 | 0 |
| 5 | rust-png fast | 283.82 / 6.81 | 788.31 / 1167.27 | 0 |
| 5 | png-ng 6 | 283.82 / 60.46 | 788.31 / 897.06 | 74 |
| 5 | rust-png balanced | 283.82 / 92.70 | 788.31 / 903.84 | 430 |
| 5 | OxiPNG 0 | 283.82 / 94.26 | 788.31 / 824.74 | 645 |
| 5 | rust-png high | 283.82 / 239.67 | 788.31 / 893.23 | 1426 |
| 5 | png-ng 9 | 283.82 / 261.66 | 788.31 / 886.67 | 1832 |
| 5 | OxiPNG 1 | 283.82 / 385.89 | 788.31 / 771.33 | 894 |
| 5 | OxiPNG 2 | 283.82 / 808.46 | 788.31 / 765.07 | 355 |

[Benchmark commands and timing boundaries](bench/README.md) · [Measurement database](bench/full-arm64.sqlite)
