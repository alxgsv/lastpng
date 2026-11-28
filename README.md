# LastPNG

LastPNG is a Rust PNG encoder with four compression levels. Its benchmark measures encoding time and output size on a corpus of 4,079 PNG files.

## Full-corpus comparison

Snapshot from November 28, 2026, on an Apple M4 Pro, using four workers. Every listed preset has a verified result for every corpus file. Times are sums of per-file encoding times in seconds. File sizes are summed in decimal MB. For inputs with up to 2,000,000 packed pixel bytes, the benchmark keeps the faster of two encoding attempts and the output from that attempt. Larger inputs are measured once.

| Encoder | Preset | Encode (s) | PNG (MB) | Pareto frontier |
|---|---|---:|---:|:---:|
| rust-png | fastest | 3.99 | 1418.88 | Yes |
| **LastPNG** | 1 | 4.45 | 1261.81 | Yes |
| rust-png | fast | 6.81 | 1167.27 | Yes |
| **LastPNG** | 2 | 18.99 | 927.81 | Yes |
| **LastPNG** | 3 | 42.79 | 865.52 | Yes |
| png-ng | 6 | 60.46 | 897.06 |  |
| rust-png | balanced | 92.70 | 903.84 |  |
| **LastPNG** | 4 | 93.74 | 842.62 | Yes |
| rust-png | high | 239.67 | 893.23 |  |
| png-ng | 9 | 261.66 | 886.67 |  |

The frontier contains rust-png fastest, LastPNG 1, rust-png fast, and LastPNG 2, 3 and 4. Each offers a smaller total output than every faster preset. The other listed presets are retained as reference points for paired comparisons. The agreed shortlist omits png-ng 1 and png-zlib 1, 6 and 9. OxiPNG, OptiPNG and ZopfliPNG did not yet have full-corpus results at the time of this snapshot.

## LastPNG against each retained reference

Pairs use identical corpus paths. The last column counts files where LastPNG wins strictly on both encoding time and complete PNG size, using the original nanoseconds and bytes before rounding. Ties contribute zero.

| LastPNG level | Reference | Time, LastPNG / reference (s) | Size, LastPNG / reference (MB) | Files won on both metrics (of 4,079) |
|---|---|---:|---:|---:|
| 1 | rust-png fastest | 4.45 / 3.99 | 1261.81 / 1418.88 | 1069 |
| 1 | rust-png fast | 4.45 / 6.81 | 1261.81 / 1167.27 | 1088 |
| 1 | png-ng 6 | 4.45 / 60.46 | 1261.81 / 897.06 | 1047 |
| 1 | rust-png balanced | 4.45 / 92.70 | 1261.81 / 903.84 | 1064 |
| 1 | rust-png high | 4.45 / 239.67 | 1261.81 / 893.23 | 940 |
| 1 | png-ng 9 | 4.45 / 261.66 | 1261.81 / 886.67 | 592 |
| 2 | rust-png fastest | 18.99 / 3.99 | 927.81 / 1418.88 | 0 |
| 2 | rust-png fast | 18.99 / 6.81 | 927.81 / 1167.27 | 4 |
| 2 | png-ng 6 | 18.99 / 60.46 | 927.81 / 897.06 | 1581 |
| 2 | rust-png balanced | 18.99 / 92.70 | 927.81 / 903.84 | 1679 |
| 2 | rust-png high | 18.99 / 239.67 | 927.81 / 893.23 | 1616 |
| 2 | png-ng 9 | 18.99 / 261.66 | 927.81 / 886.67 | 1586 |
| 3 | rust-png fastest | 42.79 / 3.99 | 865.52 / 1418.88 | 0 |
| 3 | rust-png fast | 42.79 / 6.81 | 865.52 / 1167.27 | 1 |
| 3 | png-ng 6 | 42.79 / 60.46 | 865.52 / 897.06 | 1980 |
| 3 | rust-png balanced | 42.79 / 92.70 | 865.52 / 903.84 | 1988 |
| 3 | rust-png high | 42.79 / 239.67 | 865.52 / 893.23 | 2176 |
| 3 | png-ng 9 | 42.79 / 261.66 | 865.52 / 886.67 | 1999 |
| 4 | rust-png fastest | 93.74 / 3.99 | 842.62 / 1418.88 | 0 |
| 4 | rust-png fast | 93.74 / 6.81 | 842.62 / 1167.27 | 0 |
| 4 | png-ng 6 | 93.74 / 60.46 | 842.62 / 897.06 | 970 |
| 4 | rust-png balanced | 93.74 / 92.70 | 842.62 / 903.84 | 1722 |
| 4 | rust-png high | 93.74 / 239.67 | 842.62 / 893.23 | 3071 |
| 4 | png-ng 9 | 93.74 / 261.66 | 842.62 / 886.67 | 2241 |

[Benchmark commands and timing boundaries](bench/README.md) · [Measurement database](bench/full-arm64.sqlite)
