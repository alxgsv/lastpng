# LastPNG

LastPNG is a Rust PNG encoder with six compression levels (1–6). Its benchmark measures encoding time and output size on a corpus of 4,079 PNG files. Level 1 selects Up or Sub, packs pairs of literal Huffman codes in a single lookup, and encodes zero runs with distance-one matches. Levels 5 and 6 can use an indexed palette for grayscale scans with light margins. Level 6 uses a trained row model to choose the next filter from pixel statistics and recent positions of matching byte sequences in previously filtered rows. The filter selector updates the dictionary once per byte. The final effort-11 parser searches the complete filtered stream for matches. When scoring None for RGB8 or RGBA8, the model also compares distinct byte pairs across five filters in twelve sampled patches. The 6,336 bytes of model weights in `models/higher.f32le` are embedded in the library at compile time. Levels 3–6 use None throughout for 2-bit and 4-bit indexed output.

| Preset | Rust level | When to use it |
|---:|---|---|
| 1 | `Fastest` | Minimize encoding time. |
| 2 | `Fast` | Keep encoding fast while spending more time on file size. |
| 3 | `Balanced` | Start here for a balance of encoding time and size. |
| 4 | `High` | Prioritize size with a bounded budget for filter trials. |
| 5 | `Higher` | Try alternate filters on up to 64 KiB of scanlines and compress at effort 10. |
| 6 | `MaxEffort` | **Experimental and still at an early stage of development.** Choose row filters with the embedded model and compress the complete sequence at effort 11. |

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

The frontier includes all six LastPNG levels and OxiPNG levels 1–4. LastPNG 4 is faster and smaller than OxiPNG 0 in aggregate. The shortlist omits png-ng 1 and png-zlib 1, 6 and 9.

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

The level 6 model ships with the library. See the [training guide](training/README.md) to rebuild or validate its weights.

## Pillow plugin

Install from the checkout with `python -m pip install ./python` (a Rust toolchain is
required for source builds). The platform wheel bundles LastPNG and uses
out-of-line CFFI ABI bindings. Import the plugin to register its save format.

```python
from PIL import Image
import lastpng_pillow

with Image.open("input.png") as image:
    image.save("output.png", format="LASTPNG", level=3)
```

The single-image writer accepts `1`, `L`, `I;16`, `P`, `RGB`, `LA` and `RGBA`. It reads Pillow's rows
directly. Keep the image unchanged until save returns. The default level is 3
(supported range 1–6). The plugin supports CPython and checks the exact Pillow
release before accessing its raster: 11.0.0, 11.1.0, 11.2.1, 11.3.0, 12.0.0,
12.1.0, 12.1.1, 12.2.0, 12.3.0 and 13.0.0.

Use `pnginfo` for text and ancillary chunks, and the usual `icc_profile`,
`transparency`, `dpi` and `exif` save options. An ICC profile preserves the
input color family. The plugin rejects IHDR, PLTE, tRNS, IDAT, IEND, bKGD,
hIST and sBIT in `pnginfo`, since LastPNG selects the output representation.

## C API

Run `cargo build --release` and link against `lastpng` in `target/release`.
The [C header](include/lastpng.h) defines the shared and static library interface.
Zero-initialize `lastpng_config`, then set the dimensions, PNG color type, bit
depth and compression level (1–6). For Pillow RGB or LA, select
`LASTPNG_RGBX` or `LASTPNG_LXXA` and pass the row addresses to
`lastpng_encoder_from_rows`. Keep the image and its palette and transparency
bytes alive and immutable through the write.

Use `lastpng_encoder_write_png` for a complete file. A container writer can
query `lastpng_encoder_output_info` for IHDR, write its metadata, and call
`lastpng_encoder_write_image_chunks` for PLTE, tRNS and IDAT before finishing
the file. The callback receives successive byte spans and returns zero after
writing each span in full. Both write functions consume the encoder on success
or failure. Use `lastpng_encoder_free` when abandoning a prepared encoder.
