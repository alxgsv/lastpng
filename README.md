# LastPNG

LastPNG is a Rust PNG encoder with six compression levels, a C API, and a Pillow plugin. It can change the palette, bit depth, and color type to save space. Alpha and visible colors are preserved. RGB values in fully transparent pixels may change.

| Preset | Rust level | When to use it |
|---:|---|---|
| 1 | `Fastest` | Minimize encoding time. |
| 2 | `Fast` | Favor speed with smaller files than level 1 on this corpus. |
| 3 | `Balanced` | Start here for a balance of encoding time and size. |
| 4 | `High` | Favor smaller files over encoding speed. |
| 5 | `Higher` | Use for offline encoding when file size matters more than speed. |
| 6 | `MaxEffort` | **Experimental, still in early development.** Smallest LastPNG output on this corpus. |

## Full-corpus comparison

The benchmark measures in-memory PNG encoding on an Apple M4 Pro using a corpus of 4,079 images. ZopfliPNG takes PNG bytes as input. The other encoders start from decoded pixels.

- **rust-png** is the Rust `png` crate (0.18.1).
- **png-zlib** is libpng 1.6.59 built with zlib 1.4. Preset 6 selects zlib compression level 6.
- **png-ng** is libpng 1.6.59 built with zlib-ng 2.3.3 for DEFLATE compression.
- **OxiPNG** is the Rust PNG optimizer (10.2.1), called through its raw-image API.
- **zopflipng** is the ZopfliPNG optimizer; the benchmark build pins commit `ec2eabda` with its bundled LodePNG fixes. Its default preset uses 15 iterations for DEFLATE inputs under 200,000 bytes and 5 otherwise. Preset 5 always uses 5 iterations.

**Encode (s)** sums per-image encoding times. **PNG (MB)** sums output sizes in decimal megabytes. A preset is on the **Pareto frontier** if improving either total requires giving up ground on the other among the listed presets.

| Encoder | Preset | Encode (s) | PNG (MB) | Pareto frontier |
|---|---|---:|---:|:---:|
| rust-png | fastest | 3.99 | 1418.88 |  |
| **LastPNG** | 1 | 2.94 | 1279.69 | Yes |
| rust-png | fast | 6.81 | 1167.27 | Yes |
| png-zlib | 6 | 146.11 | 916.26 |  |
| **LastPNG** | 2 | 11.47 | 914.49 | Yes |
| rust-png | balanced | 92.70 | 903.84 |  |
| png-ng | 6 | 60.46 | 897.06 |  |
| rust-png | high | 239.67 | 893.23 |  |
| png-ng | 9 | 261.66 | 886.67 |  |
| **LastPNG** | 3 | 26.53 | 837.14 | Yes |
| OxiPNG | 0 | 94.26 | 824.74 |  |
| **LastPNG** | 4 | 66.77 | 816.88 | Yes |
| **LastPNG** | 5 | 278.30 | 777.22 | Yes |
| OxiPNG | 1 | 385.89 | 771.33 | Yes |
| **LastPNG** | 6 | 638.87 | 768.54 | Yes |
| OxiPNG | 2 | 808.46 | 765.07 | Yes |
| OxiPNG | 3 | 1383.77 | 760.05 | Yes |
| zopflipng | 5 | 14119.57 | 759.05 |  |
| zopflipng | default | 14297.12 | 758.97 |  |
| OxiPNG | 4 | 1904.69 | 757.46 | Yes |
| OxiPNG | 5 | 6354.48 | 756.40 | Yes |

All listed presets have verified results for all 4,079 images.

Results updated November 30, 2026. [Benchmark method and commands](bench/README.md) · [Measurement database](bench/full-arm64.sqlite)

## LastPNG against its closest competitors

For each LastPNG level, we compare the closest presets by total time and by total size on the other encoders’ Pareto frontier. A file counts as a win when LastPNG encodes it faster and produces a smaller PNG.

| LastPNG level | Reference | Closest by | Time, LastPNG / reference (s) | Size, LastPNG / reference (MB) | Files won on both metrics |
|---|---|---|---:|---:|---:|
| 1 | rust-png fastest | Time | 2.94 / 3.99 | 1279.69 / 1418.88 | 1564 |
| 1 | rust-png fast | Size | 2.94 / 6.81 | 1279.69 / 1167.27 | 1104 |
| 2 | rust-png fast | Time | 11.47 / 6.81 | 914.49 / 1167.27 | 815 |
| 2 | png-ng 6 | Size | 11.47 / 60.46 | 914.49 / 897.06 | 2000 |
| 3 | rust-png fast | Time | 26.53 / 6.81 | 837.14 / 1167.27 | 2 |
| 3 | OxiPNG 0 | Size | 26.53 / 94.26 | 837.14 / 824.74 | 1202 |
| 4 | png-ng 6 | Time | 66.77 / 60.46 | 816.88 / 897.06 | 2124 |
| 4 | OxiPNG 0 | Size | 66.77 / 94.26 | 816.88 / 824.74 | 1862 |
| 5 | OxiPNG 1 | Time and size | 278.30 / 385.89 | 777.22 / 771.33 | 2260 |
| 6 | OxiPNG 2 | Time | 638.87 / 808.46 | 768.54 / 765.07 | 1784 |
| 6 | OxiPNG 1 | Size | 638.87 / 385.89 | 768.54 / 771.33 | 420 |

## Pillow plugin

Install from the checkout with `python -m pip install ./python` (requires Rust), or install a platform wheel with LastPNG bundled. Import `LastPNGImagePlugin` to register the `LASTPNG` save format.

```python
from PIL import Image
import LastPNGImagePlugin

with Image.open("input.png") as image:
    image.save("output.png", format="LASTPNG", level=3)
```

The plugin saves single images in modes `1`, `L`, `I;16`, `P`, `RGB`, `LA`, and `RGBA`. It reads pixel rows directly, so keep the image unchanged until `save()` returns. The default level is 3.

On CPython, the plugin supports Pillow 11.0.0, 11.1.0, 11.2.1, 11.3.0, 12.0.0, 12.1.0, 12.1.1, 12.2.0, 12.3.0, or 13.0.0.

Use `pnginfo` for text and ancillary chunks, and the usual `icc_profile`,
`transparency`, `dpi` and `exif` save options. An ICC profile preserves the
input color family. The plugin rejects IHDR, PLTE, tRNS, IDAT, IEND, bKGD,
hIST and sBIT in `pnginfo`, since LastPNG selects the output representation.

## C API

Build with `cargo build --release` and link against `lastpng` in `target/release`. Pass a contiguous pixel buffer or an array of row pointers. Keep pixel, palette, and transparency data alive and unchanged until writing finishes.

Use `lastpng_encoder_write_png` for a complete file. To write your own metadata, query `lastpng_encoder_output_info` for the header and use `lastpng_encoder_write_image_chunks` for the palette, transparency, and image data. Both writes consume the encoder. [C API and callback contract](include/lastpng.h)
