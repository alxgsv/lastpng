# LastPNG for Pillow

LastPNG adds an alternative PNG encoder and decoder to Pillow: LastPNG compression
for saving images and the Rust `png` decoder for reading PNG and APNG files.
Use it through the usual Pillow API, either selecting LastPNG when saving or
registering it as the default PNG handler. Pillow continues to handle palettes,
metadata, and animation composition.

## Installation

Requires Python 3.10 or newer and Pillow 11 through 13.0.0. See the compatibility
details below for the Pillow versions supported by the native decoder.

```sh
pip install LastPNGImagePlugin
```

Platform wheels include both native libraries and require no separate installation
of libdeflate or the Windows VC Redistributable.

## Usage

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
The default is 3.

### Save options

Use `pnginfo` for text and ancillary chunks, and the usual `icc_profile`,
`transparency`, `dpi`, and `exif` save options. When an ICC profile is supplied,
LastPNG preserves the input color family.

The plugin rejects IHDR, PLTE, tRNS, IDAT, IEND, bKGD, hIST, and sBIT in `pnginfo`,
since LastPNG selects the output representation. Raw `eXIf` and `iCCP` chunks in
`pnginfo` raise `ValueError`. Pass EXIF data with `exif=` and the uncompressed ICC
profile with `icc_profile=`.

To preserve a unitless pixel aspect ratio or exact pixels-per-metre values, pass a
single `pHYs` chunk in `pnginfo`. It is written before IDAT. Supplying both `pHYs`
and `dpi` raises `ValueError`.

HDR `mDCV` and `cLLI` chunks supplied through `pnginfo` are preserved before PLTE
and IDAT. Each is accepted once, with payload lengths of 24 and 8 bytes respectively.
An `mDCV` chunk requires an accompanying `cICP` chunk, in either input order.

## Limitations and behavior

### Formats and compatibility

The encoder saves single images in modes `1`, `L`, `I;16`, `P`, `RGB`, `LA`, and
`RGBA`. The decoder reads static PNGs, Adam7 interlaced images, and APNG frames.

On CPython, the plugin supports Pillow versions 11.0.0, 11.1.0, 11.2.1, 11.3.0,
12.0.0, 12.1.0, 12.1.1, 12.2.0, 12.3.0, and 13.0.0. Pillow ABIs outside this list
use Pillow's built-in decoder.

### Image access and animation

The plugin reads pixel rows directly, so keep the image unchanged until `save()`
returns. Serialize loading, seeking, and pixel access on the same image object.

APNG frames are decoded on demand without reading the whole animation into memory
or scanning ahead for IEND or EOF. Forward playback reads frame data once, including
gzip streams; large headers can be reread during decoder initialization. Rewinding
or retrying a native decode after an error rereads the stream. Keep the file open
while more frames are needed. Verification uses the original stream directly.

Pillow handles animation timing, seeking, blending, and disposal. Its compositor
limitations still apply, including unsupported `I;16` frame blending with `OP_OVER`.
If Pillow raises while processing metadata, transitioning between frames, or
composing a frame, subsequent loading and pixel access require reopening the image.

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

## Building from source

A Rust toolchain and a C compiler are required. Run these commands from the
repository root.

To install directly from the checkout:

```sh
python -m pip install ./python
```

To build a source distribution and a wheel:

```sh
python -m pip install build
python -m build ./python
```

The packages are written to `python/dist/`.
