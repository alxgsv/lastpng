# LastPNG

LastPNG is a Rust PNG encoder with six compression levels (1–6). Its benchmark measures encoding time and output size on a corpus of 4,079 PNG files. Level 1 selects Up or Sub, packs pairs of literal Huffman codes in a single lookup, and encodes zero runs with distance-one matches. Levels 5 and 6 can use an indexed palette for grayscale scans with light margins. Level 6 uses a trained row model to choose the next filter from pixel statistics and recent positions of matching byte sequences in previously filtered rows. The filter selector updates the dictionary once per byte. The final effort-11 parser searches the complete filtered stream for matches. When scoring None for RGB8 or RGBA8, the model also compares distinct byte pairs across five filters in twelve sampled patches. The 6,336 bytes of model weights in `models/higher.f32le` are embedded in the library at compile time. Levels 3–6 use None throughout for 2-bit and 4-bit indexed output.

| Preset | Rust level | When to use it |
|---:|---|---|
| 1 | `Fastest` | Minimize encoding time. |
| 2 | `Fast` | Keep encoding fast while spending more time on file size. |
| 3 | `Balanced` | Start here for a balance of encoding time and size. |
| 4 | `High` | Prioritize size with a bounded budget for filter trials. |
| 5 | `Higher` | Try alternate filters on up to 64 KiB of scanlines and compress at effort 10. |
| 6 | `MaxEffort` | Choose row filters with the embedded model and compress the complete sequence at effort 11. |

The [level 4 follow-up](bench/research/README.md#level-4-follow-up-on-november-28-2026) records the filter and pixel representation changes behind the current level 4 results.

## Reproduce the level 6 model

From the repository root, initialize the PNG corpus and run the training recipe. It requires a Rust toolchain, a C compiler, Make and Python with NumPy. These commands use uv to select Python 3.12 and the pinned NumPy version.

```sh
git submodule update --init corpus
uv run --python 3.12 --with-requirements training/requirements.txt make -C training reproduce
```

The recipe trains both networks from corpus pixels, writes the generated files under `training/work/`, compares the final 6,336 bytes with `models/higher.f32le`, then validates compression. Set `WORKERS=8` on the Make command to use eight workers for teacher labels. The byte comparison is the reproducibility check on arm64 macOS. Floating-point training can differ across platforms.

| Stage | Source | What it learns |
|---|---|---|
| Teacher | [teacher/build.py](training/teacher/build.py) and [origins.csv](training/teacher/origins.csv) | At the recorded row positions, force each PNG filter and finish encoding the image. Train on the resulting byte costs, add entropy features, then distill the row policy and 32-row band preferences into a 62-input network. The C label generator implements the row-bounded parser used to obtain the original costs. |
| Row examples | [prepare.py](training/prepare.py) and [split.csv](training/split.csv) | Run the teacher through the Rust scorer with the live dictionary. On 104 screenshots, label sampled rows by the smallest compressed 32-row band at effort 10. Another 106 images supply replay examples to retain the teacher’s preferences. |
| Shipped model | [train.py](training/train.py) | Add two byte-pair features to the teacher, retain its 24 hidden units and fit for the selected 12 epochs. Write the weights in input-major order as little-endian float32. |

To evaluate an existing checkpoint, run `make -C training validate WEIGHTS=/absolute/path/to/weights.f32le`. The default is the shipped checkpoint. The runner encodes 34 validation images and 62 test images at level 6, verifies decoded dimensions, alpha and visible samples, and compares each IDAT size with the recorded arm64 baseline. Neither set contributes training rows. The baseline totals are 2,473,698 and 6,275,241 bytes respectively.

## Full-corpus comparison

Level 2 tries palette reduction on RGB and RGBA images and can encode transparency with a color key. It scores row filters on up to two 64-byte windows and uses the level 1 DEFLATE backend, with a fixed-Huffman encoder for streams up to 512 bytes. Levels 3 and 4 use compressed filter probes, exact adaptive scoring, and final libdeflate efforts 5 and 8 respectively. Level 4 compares the selected filters with all-None on up to 16 KiB of scanlines. Levels 4–6 can reorder an input 8-bit indexed palette and change RGB beneath zero alpha in RGBA8 images. Levels 5 and 6 also consider reordering palettes generated during truecolor conversion. Alpha and visible color samples are preserved.

Snapshot from November 29, 2026, on an Apple M4 Pro, using four workers for LastPNG levels 1–4 and most reference presets, and eight for LastPNG levels 5–6. OxiPNG 3 used ten workers on 4,076 files and four on three. OxiPNG 4 used ten workers on 4,078 files and four on one. Every listed preset has a verified result for every corpus file. Times are sums of per-file encoding times in seconds. File sizes are summed in decimal MB. For inputs with up to 2,000,000 packed pixel bytes, the benchmark keeps the faster of two encoding attempts and the output from that attempt. Larger inputs are measured once.

| Encoder | Preset | Encode (s) | PNG (MB) | Pareto frontier |
|---|---|---:|---:|:---:|
| **LastPNG** | 1 | 2.99 | 1279.69 | Yes |
| rust-png | fastest | 3.99 | 1418.88 |  |
| **LastPNG** | 2 | 6.21 | 1114.90 | Yes |
| rust-png | fast | 6.81 | 1167.27 |  |
| **LastPNG** | 3 | 26.62 | 837.14 | Yes |
| png-ng | 6 | 60.46 | 897.06 |  |
| **LastPNG** | 4 | 66.65 | 816.88 | Yes |
| rust-png | balanced | 92.70 | 903.84 |  |
| OxiPNG | 0 | 94.26 | 824.74 |  |
| rust-png | high | 239.67 | 893.23 |  |
| png-ng | 9 | 261.66 | 886.67 |  |
| **LastPNG** | 5 | 280.39 | 777.22 | Yes |
| OxiPNG | 1 | 385.89 | 771.33 | Yes |
| **LastPNG** | 6 | 654.23 | 768.54 | Yes |
| OxiPNG | 2 | 808.46 | 765.07 | Yes |
| OxiPNG | 3 | 1383.97 | 760.05 | Yes |
| OxiPNG | 4 | 1904.69 | 757.46 | Yes |

The frontier includes all six LastPNG levels and OxiPNG levels 1–4. LastPNG 4 is faster and smaller than OxiPNG 0 in aggregate. The shortlist omits png-ng 1 and png-zlib 1, 6 and 9. The [OxiPNG preset analysis](bench/research/README.md#oxipng-compression-presets) examines the contributions of filter selection, pixel representation and DEFLATE effort.

## LastPNG against its closest competitors

For each LastPNG level, the table selects the closest reference by total encoding time and by total PNG size. It uses absolute differences before rounding. Candidates are the presets in the summary above that are Pareto-optimal among the other encoders. Each comparison covers the same 4,079 files. A file counts as a win when LastPNG is strictly faster and produces a smaller PNG.

| LastPNG level | Reference | Closest by | Time, LastPNG / reference (s) | Size, LastPNG / reference (MB) | Files won on both metrics |
|---|---|---|---:|---:|---:|
| 1 | rust-png fastest | Time | 2.99 / 3.99 | 1279.69 / 1418.88 | 1574 |
| 1 | rust-png fast | Size | 2.99 / 6.81 | 1279.69 / 1167.27 | 1102 |
| 2 | rust-png fast | Time and size | 6.21 / 6.81 | 1114.90 / 1167.27 | 1406 |
| 3 | rust-png fast | Time | 26.62 / 6.81 | 837.14 / 1167.27 | 2 |
| 3 | OxiPNG 0 | Size | 26.62 / 94.26 | 837.14 / 824.74 | 1202 |
| 4 | png-ng 6 | Time | 66.65 / 60.46 | 816.88 / 897.06 | 2131 |
| 4 | OxiPNG 0 | Size | 66.65 / 94.26 | 816.88 / 824.74 | 1874 |
| 5 | OxiPNG 1 | Time and size | 280.39 / 385.89 | 777.22 / 771.33 | 2267 |
| 6 | OxiPNG 2 | Time | 654.23 / 808.46 | 768.54 / 765.07 | 1734 |
| 6 | OxiPNG 1 | Size | 654.23 / 385.89 | 768.54 / 771.33 | 401 |

[Benchmark commands and timing boundaries](bench/README.md) · [Measurement database](bench/full-arm64.sqlite)
