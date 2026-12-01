# LastPNG for Pillow

Save PNG images from Pillow with LastPNG. Install with `pip install LastPNGImagePlugin`,
then import the plugin to register the `LASTPNG` format.

```python
from PIL import Image
import LastPNGImagePlugin

with Image.open("input.png") as image:
    image.save("output.png", format="LASTPNG", level=3)
```

Choose a compression level from 1 (fastest) to 6 (experimental, highest effort).
The default is 3. The plugin supports single images in modes `1`, `L`, `I;16`,
`P`, `RGB`, `LA`, and `RGBA`. Platform wheels bundle the encoder. Building
from source requires a Rust toolchain and a C compiler.

To install from a repository checkout, run `python -m pip install ./python` from
the repository root.

The plugin reads pixel rows directly, so keep the image unchanged until `save()` returns.

## Compatibility

On CPython, the plugin supports Pillow versions 11.0.0, 11.1.0, 11.2.1, 11.3.0,
12.0.0, 12.1.0, 12.1.1, 12.2.0, 12.3.0, and 13.0.0.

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
