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
The default is 3. The plugin supports single images in modes `1`, `L`, `I;16`,
`P`, `RGB`, `LA`, and `RGBA`. Platform wheels bundle the encoder and decoder. Building
from source requires a Rust toolchain and a C compiler.

To install from a repository checkout, run `python -m pip install ./python` from
the repository root.

The plugin reads pixel rows directly, so keep the image unchanged until `save()` returns.

## Compatibility

On CPython, the plugin supports Pillow versions 11.0.0, 11.1.0, 11.2.1, 11.3.0,
12.0.0, 12.1.0, 12.1.1, 12.2.0, 12.3.0, and 13.0.0.

Pillow handles palettes and metadata. APNGs, truncated-image mode and Pillow ABIs
outside the compatibility list use Pillow's built-in decoder.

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
