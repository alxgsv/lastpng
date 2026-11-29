# PNG encoder benchmark

The benchmark runs LastPNG and six reference encoder configurations on macOS arm64 and Linux amd64. It uses existing PNGs from the sibling corpus directory. By default four Python worker threads call the encoder APIs through CFFI in the coordinator process. LastPNG, rust-png and oxipng share a Rust adapter library. OptiPNG uses mutable global state, so each worker gets its own linked instance. Each adapter measures its own work with a monotonic clock.

## Linux amd64 with Docker

Run from the repository root. The image contains the native reference encoders and build tools. The shell mounts the checkout at `/work`, builds the Rust adapters from the mounted sources and opens in `/work/bench`. Cargo keeps Linux build artifacts in a Docker volume. Use a native amd64 host for timing comparisons.

```sh
git submodule update --init corpus
make -C bench docker_build
make -C bench docker_shell

# Inside the shell, measure all seven encoders and save the database in bench/.
python benchmark.py full-amd64.sqlite --workers 4
```

## Native macOS build

The recorded build used Apple M4 Pro, macOS 27.2.1, Rust 1.94.0, Apple command-line developer tools, and the Homebrew packages below. Cargo.lock pins the Rust dependencies. Run these commands from the repository root.

```sh
brew install cmake libpng zlib zopfli uv
git submodule update --init corpus
uv sync --project bench --locked
bash bench/build.sh
uv run --project bench --locked bench/benchmark.py bench/run-arm64.sqlite --workers 4
```

Use a new database filename for each new run. Every run uses the full corpus unless explicit image-size filters are supplied. By default (`--repeats 2`), inputs up to and including `--repeat-max-mb 2` (2,000,000 bytes by default) are measured twice. Larger inputs are measured once. The limit counts native pixel rows, rounding each packed row up to a whole byte before multiplying by height. A zero limit runs every image once. To continue, rerun the same command. The coordinator checks the stored settings and retries failed and missing attempts. Keep the same adapter builds and presets for a resumed run.

To remeasure LastPNG across all 4,079 images, run the Make target below. It rebuilds the Rust adapter and replaces the LastPNG measurements in `bench/iteration-arm64.sqlite` on arm64 or `bench/iteration-amd64.sqlite` on amd64. Levels 1–4 use four workers and the default repeat policy. Levels 5–6 use eight workers and one attempt per image.

```sh
make -C bench iteration
```

```sh
uv run --project bench --locked bench/benchmark.py bench/run-arm64.sqlite --encoder png-zlib png-ng rust-png --workers 4
```

Add `--overwrite` to clear previous results and attempts for the selected encoders, presets and files before measuring them again. The fastest new repeat wins. After an interruption, rerun the command without `--overwrite` to finish the pending measurements. Use `--overwrite --repeats 1` to switch just the selected measurements to one attempt. Their repeat counts are saved with the selection, so `--repeats` is optional when resuming.

To measure a subset, filter by pixel count or packed pixel bytes.

```sh
uv run --project bench --locked bench/benchmark.py bench/subset-arm64.sqlite --encoder lastpng --min-pixels 4096 --raw-bytes-below 2000000 --workers 4
```

OxiPNG supports up to ten workers across independent jobs. OptiPNG supports four. Send SIGTERM to let in-flight jobs finish before stopping. SQLite readers can inspect progress during the run.

The build directory contains absolute install names for the private dynamic libraries. Rebuild after moving the checkout. The build downloads the libpng 1.6.59, zlib-ng 2.3.3 and OptiPNG 7.9.1 releases if their source directories are absent.

## Measurement boundaries

| Adapter | Presets | Timed operation |
|---|---|---|
| png-zlib | 1, 6, 9 | Native rows to PNG in memory using libpng 1.6.59 and Homebrew zlib 1.4. Includes creation of write state, all five candidate filters and output allocation through completion of IEND. |
| png-ng | 1, 6, 9 | Same source and settings as png-zlib, using a separate libpng build and private zlib-ng 2.3.3 with ZLIB_COMPAT enabled. |
| rust-png | fastest, fast, balanced, high | Native rows to PNG in memory through Encoder::new, write_header, write_image_data and Writer::finish in png 0.18.1. |
| lastpng | 1 through 6 | Native rows to PNG in memory through lastpng::encode. Includes pixel representation checks and conversion, filtering, compression and PNG framing. Level 1 packs literal pairs and zero runs. Level 2 adds palette and transparency-key reduction and sampled adaptive row filters. Level 5 uses a greedy LZ filter estimate followed by effort 10. Level 6 scores filters against the effort-11 compressor state. |
| oxipng | 0 through 6 | Native rows to PNG in memory, including palette conversion for the API, RawImage::new and create_optimized_png in OxiPNG 10.2.1. Hidden color optimization enabled, parallel feature disabled. |
| optipng | 2, 7 | opng_optimize in 7.9.1, from input filepath to temporary output filepath. Includes file I/O and input decoding. Force enabled to produce a new IDAT. |
| zopflipng | default, 5 | Original PNG in memory to PNG in memory through the C++ ZopfliPNGOptimize API in Homebrew zopfli 1.0.3. Default uses 15 and 5 iterations for small and large inputs respectively. Preset 5 sets both to 5. Lossy transparent enabled, lossy 8-bit disabled. |

Input read and deinterlacing happen before timing for the raw adapters. They receive native packed rows and start with the source palette and transparency key where applicable. Process startup, Python and temporary file transport are outside those timers. File I/O inside OptiPNG is part of its measurement. Timing comparisons should use the same boundary.

The Python coordinator loads one decoder library (libpng 1.6.59 + zlib 1.4) at startup. All worker threads call it in that same process for every encoder, preset and repeat. Each call decodes its output PNG from memory to unassociated RGBA16 using its own libpng read state. The native decoder timer includes state setup, output allocation and sample expansion. File reads, reference decoding and pixel comparison are outside the timer. Verification checks dimensions, every alpha value, and exact 16-bit color wherever alpha is nonzero. LastPNG, rust-png and OxiPNG pass their output buffer directly to verification and filter extraction. The other adapters use a temporary output path per worker.

For LastPNG 1–2 and rust-png fastest/fast, a worker can process up to four pending attempts for one image together. It reuses the native packed input and an independently decoded libpng reference within that group. Both groups and the attempts inside them are shuffled deterministically. Each attempt still encodes its own output, times an independent decode, verifies pixels and records its scanline filters. The group lifetime bounds memory use and can affect cache warmth relative to older runs.

Filter extraction uses libdeflate outside the timers. It checks the inflated length against the scanline layout, including Adam7 passes.

## Read the results

The images table uses corpus-relative paths. The measurements table includes status, timings in nanoseconds, PNG and IDAT payload sizes in bytes, output color type, bit depth, Adam7 flag and one filter byte per output scanline in PNG pass order. For each selected libpng adapter, new runs record the Mach-O dependency chain and the libraries loaded in the coordinator process.

Each row in `measurements` holds the fastest verified encode for one image, encoder and preset. Its decode time and sizes come from the same attempt. Sum these rows for per-preset totals.

```sql
SELECT encoder, preset, count(*) AS images, sum(png_bytes) AS bytes,
       round(sum(encode_ns)/1e6, 1) AS encode_ms,
       round(sum(decode_ns)/1e6, 1) AS decode_ms
FROM measurements WHERE status = 'ok'
GROUP BY encoder, preset;
```
