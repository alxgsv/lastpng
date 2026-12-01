# LastPNG for Pillow

Read and write PNG images in Pillow with Rust decoding and LastPNG compression.

```sh
pip install LastPNGImagePlugin
```

```python
from PIL import Image
import LastPNGImagePlugin

# Select LastPNG explicitly when saving.
with Image.open("input.png") as image:
    image.save("output.png", format="LASTPNG", level=3)

# Use Rust decoding and LastPNG encoding by default throughout the process.
LastPNGImagePlugin.register_as_default()
with Image.open("input.png") as image:
    image.save("output.png", level=3)
```

To enable only Rust decoding, use this initialization instead:

```python
import LastPNGImagePlugin

# Enable Rust decoding and keep the current PNG encoder.
LastPNGImagePlugin.register_as_default(encoder=False)
```

Choose a compression level from 1 (fastest) to 6 (experimental, highest effort).
The default is 3. The encoder supports single images in modes `1`, `L`, `I;16`,
`P`, `RGB`, `LA`, and `RGBA`. Platform wheels bundle the encoder and decoder. Building
from source requires a Rust toolchain and a C compiler.

To install from a repository checkout, run `python -m pip install ./python` from
the repository root.

GitHub Actions builds wheels on every push: manylinux 2.28 and musllinux 1.2 for
x86_64 and ARM64, macOS 11 universal2, and Windows x64 (MSVC). Each wheel contains both native libraries,
including the encoder's vendored libdeflate. The checks verify binary architecture,
private exports, dynamic dependencies, and loading without Pillow or CFFI.
Each platform is tested with all supported Pillow versions on CPython 3.12.
CPython 3.10, 3.11, 3.13, and 3.14 are also tested with Pillow 13.0.0.
Wheels are retained as workflow artifacts; publishing remains manual.
Windows wheels statically link the C runtime and require no separate VC Redistributable.
All platforms build wheels from the same sdist, produced once at the start of the workflow.

To build a universal2 wheel locally, install both Rust targets and run:

```sh
rustup target add aarch64-apple-darwin x86_64-apple-darwin
ARCHFLAGS='-arch arm64 -arch x86_64' MACOSX_DEPLOYMENT_TARGET=11.0 \
    python -m pip wheel --no-deps --wheel-dir wheels ./python
```

The plugin reads pixel rows directly, so keep the image unchanged until `save()` returns.
Serialize loading, seeking, and pixel access on the same image object.

## Compatibility

On CPython, the plugin supports Pillow versions 11.0.0, 11.1.0, 11.2.1, 11.3.0,
12.0.0, 12.1.0, 12.1.1, 12.2.0, 12.3.0, and 13.0.0.

Pillow handles palettes and metadata. Rust decodes PNG images and APNG frames;
Pillow handles animation timing, seeking, blending, and disposal. A Rust Reader
reads APNG data from the Python stream as needed, buffering input in 8 KiB blocks,
and decodes successive frames directly into Pillow. A shared buffer retains the
current frame's compressed bytes and intervening metadata until both readers
have passed them, then releases them in batches. Forward playback reads the
underlying frame data once, including gzip streams. Large pre-image headers can
be reread when initializing Rust instead of being retained in memory. Replay
storage is disabled after the final frame. There is no whole-animation snapshot
or preliminary search for IEND or EOF. Rewinding or retrying a native decode after
an error recreates the Reader and rereads the stream. If Pillow raises while
processing metadata, transitioning between frames, or composing a frame, subsequent load and pixel access raise
an error requiring the image to be reopened. The file must remain open while more
frames are needed. Verification uses the original stream directly.
Pillow ABIs outside the compatibility list use
Pillow's built-in decoder. Pillow's animation compositor limitations still apply,
including unsupported `I;16` frame blending with `OP_OVER`.

### Damaged PNGs

With `PIL.ImageFile.LOAD_TRUNCATED_IMAGES = True`, the Rust decoder accepts early
EOF, missing pixel rows and damaged compressed image data. It retains complete
decoded rows, including Adam7 pass rows. Unrecovered pixels retain their initial
contents: zeroes for new images, or the existing canvas for APNG frame rectangles.
CRC and Adler-32 validation are disabled in this mode. Pillow still parses the
headers, metadata, and APNG frame controls, including frame sequence validation.

Recovery can differ from Pillow's zlib decoder. The two decompressors can recover
different numbers of rows from an incomplete DEFLATE stream and can stop at
different positions after a corrupt byte. Consequently, the pixels recovered from
a damaged stream can differ. Rust's structural checks before image decoding and
its working-memory limits for static PNGs still apply and can reject inputs
accepted by Pillow. APNG decoding disables Rust png's internal allocation budget:
version 0.18.1 incorrectly charges it cumulatively across frames. Pillow still
controls the destination image allocation.
With truncated loading disabled, Rust reports corrupt static PNG IDAT checksums
and the plugin requires a readable chunk header after frame data; Pillow can
accept some of these files during `load()`. APNG fdAT CRC errors are accepted by
Rust png's default ancillary-chunk policy, as they are by Pillow's decoder.

## Save options

Use `pnginfo` for text and ancillary chunks, and the usual `icc_profile`,
`transparency`, `dpi`, and `exif` save options. When an ICC profile is supplied,
LastPNG preserves the input color family. The plugin rejects IHDR, PLTE, tRNS,
IDAT, IEND, bKGD, hIST, and sBIT in `pnginfo`, since LastPNG selects the output representation.
Raw `eXIf` and `iCCP` chunks in `pnginfo` raise `ValueError`. Pass EXIF data with
`exif=` and the uncompressed ICC profile with `icc_profile=`.
To preserve a unitless pixel aspect ratio or exact pixels-per-metre values, pass a single
`pHYs` chunk in `pnginfo`. It is written before IDAT. Supplying both `pHYs` and `dpi` raises
`ValueError`.
HDR `mDCV` and `cLLI` chunks supplied through `pnginfo` are preserved before PLTE
and IDAT. Each is accepted once, with payload lengths of 24 and 8 bytes respectively.
An `mDCV` chunk requires an accompanying `cICP` chunk, in either input order.
