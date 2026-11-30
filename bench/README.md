# Image encoder benchmark

The benchmark runs LastPNG and five reference encoder configurations on macOS arm64 and Linux amd64. It uses existing PNGs from the sibling corpus directory. By default four Python worker threads call the encoder APIs through CFFI in the coordinator process. LastPNG, rust-png and oxipng share a Rust adapter library. Each adapter measures its own work with a monotonic clock.

Select ImageZero or lossless WebP explicitly with `--encoder imagezero` or `--encoder webp`. The default selection includes the six PNG encoders. All encoders run single-threaded within each worker.

## Linux amd64 with Docker

Run from the repository root. The image contains the native reference encoders and build tools. The shell mounts the checkout at `/work`, builds the Rust adapters from the mounted sources and opens in `/work/bench`. Cargo keeps Linux build artifacts in a Docker volume. Use a native amd64 host for timing comparisons.

```sh
git submodule update --init corpus
make -C bench docker_build
make -C bench docker_shell

# Inside the shell, measure all six encoders and save the database in bench/.
python benchmark.py full-amd64.sqlite --workers 4
```

## Native macOS build

The recorded build used Apple M4 Pro, macOS 27.2.1, Rust 1.94.0, Apple command-line developer tools, and the Homebrew packages below. Cargo.lock pins the Rust dependencies. Run these commands from the repository root.

```sh
brew install cmake zlib webp uv
git submodule update --init corpus
uv sync --project bench --locked
bash bench/build.sh
uv run --project bench --locked bench/benchmark.py bench/run-arm64.sqlite --workers 4
```

By default (`--repeats 2`), inputs up to and including `--repeat-max-mb 2` (2,000,000 bytes by default) are measured twice. Larger inputs are measured once. The limit counts native pixel rows, rounding each packed row up to a whole byte before multiplying by height. A zero limit runs every image once. To continue, rerun the same command. Successful measurements are skipped; failed and missing measurements are retried.

A series identifies `(corpus, os, arch, encoder, preset)`, where `os` is the platform (`darwin` or `linux`), without its version. Before writing anything, the coordinator checks every selected series for matching CPU, workers, repeat count, repeat size limit and timing boundary. Conflicts list the affected series, saved values and recommended flags or `--overwrite`. Encoder versions come from the loaded adapters. A changed version only produces a warning; resuming retains the series' original version and successful measurements. Omitted flags use CLI defaults, including on resume. Image selection only determines the current jobs; it is not stored in series metadata. The corpus is assumed immutable and is not checked for changes.

On resume, series where every selected image already has status `ok` or `unsupported` are skipped without checking settings. Series with missing or failed measurements still require compatible settings. `--overwrite` continues to replace all selected series.

To remeasure LastPNG across all 4,079 images, run the Make target below. It rebuilds the Rust adapter and replaces the LastPNG measurements in `bench/iteration-arm64.sqlite` on arm64 or `bench/iteration-amd64.sqlite` on amd64. Levels 1–4 use four workers and the default repeat policy. Levels 5–6 use eight workers and one attempt per image.

```sh
make -C bench iteration
```

```sh
uv run --project bench --locked bench/benchmark.py bench/run-arm64.sqlite --encoder png-zlib png-ng rust-png --workers 4
```

Add `--overwrite` to clear all results of the selected series, including files outside the current image selection, and replace their settings before measuring. The fastest new repeat wins. After an interruption, rerun the command without `--overwrite` to finish the pending measurements. Each measurement executes all its repeats together. If interrupted before completing them, it is discarded and rerun in full on resume. Use `--overwrite --repeats 1` to switch the selected series to one attempt per image.

To measure a subset, filter by pixel count or packed pixel bytes.

```sh
uv run --project bench --locked bench/benchmark.py bench/subset-arm64.sqlite --encoder lastpng --min-pixels 4096 --raw-bytes-below 2000000 --workers 4
```

OxiPNG supports up to ten workers across independent jobs. Send SIGTERM to let in-flight jobs finish before stopping. SQLite readers can inspect progress during the run.

The build directory contains absolute install names for the private dynamic libraries. Rebuild after moving the checkout. The build downloads libpng 1.6.59, zlib-ng 2.3.3, Zopfli commit `ec2eabdaa8721aeef3028d2c7a82e05373db4eaf` and ImageZero commit `97427ac739fd8f93772fe54987154d81bdb5d859` if their source directories are absent. Both builds link Zopfli statically into its adapter and compile ImageZero's codec sources directly into its adapter with `-O3`.

## ImageZero

```sh
uv run --project bench --locked bench/benchmark.py bench/full-arm64.sqlite --encoder imagezero --workers 4
```

ImageZero has one preset, `default`, and produces IZ bytes rather than PNG. Only RGB and RGBA inputs are accepted. Input preparation removes fully opaque alpha and reduces 16-bit samples only when each value is exactly representable at 8 bits. Grayscale and palette inputs, images with transparency, other 16-bit samples or dimensions above 16,384 are recorded as `unsupported`, with zero encode attempts. They are skipped on resume and do not count as errors. Compare totals with other encoders on the same supported image set.

No database migration is needed: `png_bytes` holds the IZ output size for ImageZero, while `idat_bytes`, output color/depth, Adam7 and filters remain NULL. Verification decodes IZ and compares every RGB byte against the original PNG's lossless RGB8 representation. Input preparation and verification are outside the encode timer; output allocation and encoding are inside it.

## Measurement boundaries

For lossless WebP, `--encoder webp` measures all ten libwebp lossless presets (equivalent to `cwebp -z 0` through `-z 9`, each with `-exact`). Use `--preset` to select individual levels. WebP accepts RGBA8-equivalent inputs up to 16,383 pixels per dimension. Every 16-bit sample must convert exactly to 8 bits. As with ImageZero, incompatible inputs get status `unsupported` and zero attempts. Successful measurements store the WebP stream length in `png_bytes` and leave PNG-specific fields NULL. Verification decodes the WebP and checks dimensions and all RGBA bytes, including RGB under fully transparent pixels.

| Adapter | Presets | Timed operation |
|---|---|---|
| png-zlib | 1–9 | Native rows to PNG in memory using libpng 1.6.59 and Homebrew zlib 1.4. Includes creation of write state, all five candidate filters and output allocation through completion of IEND. |
| png-ng | 1–9 | Same source and settings as png-zlib, using a separate libpng build and private zlib-ng 2.3.3 with ZLIB_COMPAT enabled. |
| rust-png | fastest, fast, 1–5, balanced (6), 7–8, high (9) | Native rows to PNG in memory through Encoder::new, write_header, write_image_data and Writer::finish in png 0.18.1. Levels 1–9 use adaptive filtering. |
| lastpng | 1 through 6 | Native rows to PNG in memory through lastpng::encode. Includes pixel representation checks and conversion, filtering, compression and PNG framing. Level 1 packs literal pairs and zero runs. Level 2 adds palette and transparency-key reduction and sampled adaptive row filters. Level 5 uses a greedy LZ filter estimate followed by effort 10. Level 6 scores filters against the effort-11 compressor state. |
| oxipng | 0 through 6 | Native rows to PNG in memory, including palette conversion for the API, RawImage::new and create_optimized_png in OxiPNG 10.2.1. Hidden color optimization enabled, parallel feature disabled. |
| zopflipng | default, 5 | Original PNG in memory to PNG in memory through the C++ ZopfliPNGOptimize API at commit `ec2eabda`, including its bundled LodePNG fixes. Default uses 15 and 5 iterations for small and large inputs respectively. Preset 5 sets both to 5. Lossy transparent enabled, lossy 8-bit disabled. |
| imagezero | default | RGB8 pixels to an IZ stream through `IZ::encodeImage` at commit `97427ac7`. Includes output allocation and stream dimensions; input decoding and lossless RGB preparation are outside the timer. |
| webp | 0–9 | RGBA8 pixels to lossless WebP through libwebp. Timing includes encoder setup, RGBA import, encoding and output allocation. PNG decoding, RGBA8 preparation and verification are outside the timer. |

Input read and deinterlacing happen before timing for the raw adapters. They receive native packed rows and start with the source palette and transparency key where applicable. Process startup and Python are outside those timers. All adapters return owned PNG buffers in memory. Timing comparisons should use the same boundary.

The Python coordinator uses png 0.18.1 in the Rust adapter to decode references and outputs. Each call decodes its output PNG from memory to unassociated RGBA8 for inputs up to 8 bits per sample and RGBA16 for 16-bit inputs. Mixed-depth comparisons expand each 8-bit value exactly to 16 bits. Verification checks dimensions, every alpha value, and exact color wherever alpha is nonzero. All encoders pass their output buffers directly to verification. Decoding and pixel verification are outside the encode timer. The decoder and its timing are not recorded or checked when resuming. The libpng verifier remains available for independent checks.

For LastPNG 1–2 and rust-png fastest/fast, a worker can process up to four measurements for one image together. It reuses native packed input and a decoded Rust PNG reference within that group. Groups and their measurements are shuffled deterministically. Each measurement runs its repeats sequentially and chooses the fastest verified output, retaining the first on equal times. The group lifetime bounds memory use and can affect cache warmth relative to older runs.

Every attempt undergoes pixel verification. Filter extraction uses libdeflate outside the encode timer, once for the winning output of each completed measurement. Filters are stored in filters_zcompressed as zlib streams compressed by zlib-ng at level 5. Extraction checks the inflated length against the scanline layout, including Adam7 passes. Separate migrate_filters and migrate_attempts functions upgrade filter storage and transfer attempt counts before removing the attempts table. migrate_series moves execution parameters and encoder profiles into benchmark_series. Before any migration, conflicting historical settings within a series cause an error listing all affected series. Counts unavailable in historical databases are NULL.

## Read the results

Plot selected libraries on the intersection of their successful samples:

```sh
uv run --project bench --locked --extra plot bench/plot.py bench/full-arm64.sqlite \
    --encoder imagezero lastpng:1,2,3 rust-png --output research/comparison.svg
```

`--encoder name` includes all its current presets; `name:1,2,3` selects individual presets.
Omit `--encoder` to include all libraries and their current presets in the database.
Add `--linear` for a linear time axis starting at zero; the default is logarithmic.
This option does not affect `--speed`.
Add `--speed` to plot encoding speed in MPx/s instead of time. Each point is total
megapixels divided by total encoding seconds. Thin horizontal bars with end caps show
the p10–p90 range of individual image speeds, with equal weight per image and linear
percentile interpolation. The aggregate speed can fall outside that range.
Retired presets are excluded unless explicitly selected. Every point uses the same image set,
with total encoding time on a logarithmic axis and total encoded size in MB on a linear axis.
The size axis starts at zero only when the space below the smallest value occupies at most
half its height. Output can be SVG or PNG. Series must share a corpus, platform and CPU.

The images table uses `(corpus, path)` keys with corpus-relative paths. The measurements table includes the number of executed attempts (including failures), status, encode time in nanoseconds, PNG and IDAT payload sizes in bytes, output color type, bit depth, Adam7 flag and zlib-compressed filter bytes in filters_zcompressed (one byte per output scanline after decompression, in PNG pass order). For each selected libpng adapter, the benchmark records the dependency chain and libraries loaded in the coordinator process. Each result references benchmark_series through series_id; its key is `(path, series_id)`. Series store the environment, encoder and preset, encoder version, timing boundary, worker count, repeat policy and Rust toolchain. The toolchain is informational. Encoder names and presets are not repeated in measurement rows. Existing decoder and decode-time columns, if present, are unused.

Each row in `measurements` holds the fastest verified encode for one image, encoder and preset. Its sizes come from the same attempt. Sum these rows for per-preset totals. A successful attempt is selected even if other repeats failed. If every attempt fails, one failed measurement is stored. measurements.attempts counts all executed attempts; individual attempts and the winning attempt number are not stored.

```sql
SELECT s.corpus, s.os, s.arch, s.encoder, s.preset, count(*) AS images, sum(png_bytes) AS bytes,
       round(sum(encode_ns)/1e6, 1) AS encode_ms
FROM measurements m JOIN benchmark_series s ON s.id=m.series_id
WHERE status = 'ok'
GROUP BY s.id;
```
