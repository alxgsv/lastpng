"""Import for LASTPNG saves. Call register_as_default() to use the Rust PNG decoder."""

import ctypes
import struct
import sys
import zlib
from functools import lru_cache
from pathlib import Path

import PIL
from PIL import Image, ImageFile, PngImagePlugin

from _lastpng import _abi
from _lastpng._abi import ffi


# Audited prefixes from src/libImaging/Imaging.h up to and including image.
_LAYOUTS = {
    **dict.fromkeys(("11.0.0", "11.1.0", "11.2.1", "11.3.0"), "Imaging11 *"),
    **dict.fromkeys(("12.0.0", "12.1.0", "12.1.1", "12.2.0", "12.3.0", "13.0.0"), "Imaging12 *"),
}


@lru_cache(maxsize=2)
def _library(stem="lastpng"):
    name = {"darwin": f"lib{stem}.dylib", "win32": f"{stem}.dll"}.get(sys.platform, f"lib{stem}.so")
    return ffi.dlopen(str(Path(_abi.__file__).with_name(name)))


def _raster(capsule, layout, size):
    get_pointer = ctypes.pythonapi.PyCapsule_GetPointer
    get_pointer.argtypes = (ctypes.py_object, ctypes.c_char_p)
    get_pointer.restype = ctypes.c_void_p
    raster = ffi.cast(layout, get_pointer(capsule, b"Pillow Imaging"))
    if (raster.xsize, raster.ysize) != size or raster.image == ffi.NULL:
        raise OSError("unexpected Pillow raster layout")
    return raster


class _PngDecoder(ImageFile.PyDecoder):
    _pulls_fd = True

    def decode(self, buffer):
        # The tile offset is the start of the first IDAT payload. Bound the
        # input at the next chunk header, even for a PNG embedded in a stream.
        fp = self.fd
        fp.seek(-8, 1)
        length, name = struct.unpack(">I4s", ImageFile._safe_read(fp, 8))
        if name != b"IDAT":
            raise OSError("missing PNG image data")
        while name == b"IDAT":
            fp.seek(length + 4, 1)
            length, name = struct.unpack(">I4s", ImageFile._safe_read(fp, 8))
        end = fp.tell()
        fp.seek(0)
        data = ImageFile._safe_read(fp, end)
        # Pillow's load_end starts at the final IDAT CRC and reads trailing metadata.
        fp.seek(end - 12)
        capsule = self.im.ptr
        raster = _raster(capsule, _LAYOUTS[PIL.__version__], self.im.size)
        pixel_bytes = {"1": 1, "P": 1, "L": 1, "I;16": 2, "RGB": 4, "RGBA": 4, "LA": 4}
        error = ffi.new("char[256]")
        if _library("lastpng_decoder").lastpng_decode_pillow_rows(
            data, len(data), ffi.cast("uint8_t *const *", raster.image),
            raster.xsize, raster.ysize, raster.xsize * pixel_bytes[self.im.mode], error,
        ):
            raise OSError(ffi.string(error).decode(errors="replace"))
        return -1, 0


class _PngImageFile(PngImagePlugin.PngImageFile):
    def load_prepare(self):
        super().load_prepare()
        if (self.png.im_n_frames is None and not ImageFile.LOAD_TRUNCATED_IMAGES
                and sys.implementation.name == "cpython" and PIL.__version__ in _LAYOUTS):
            self.tile = [self.tile[0]._replace(codec_name="lastpng_png")]
            self._PngImageFile__idat = 0


def _metadata(im, icc):
    before, after = [], []
    single = {b"cHRM", b"cICP", b"gAMA", b"tIME", b"sRGB", b"pHYs"}
    dpi = im.encoderinfo.get("dpi")
    if icc:
        before.append((b"iCCP", b"ICC Profile\0\0" + zlib.compress(icc)))
        single.remove(b"sRGB")
    info = im.encoderinfo.get("pnginfo")
    for chunk in info.chunks if info is not None else ():
        name, data = chunk[:2]
        if name == b"eXIf":
            raise ValueError("eXIf in pnginfo: pass EXIF data with exif=")
        if name == b"iCCP":
            raise ValueError("iCCP in pnginfo: pass the uncompressed ICC profile with icc_profile=")
        if name in {b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND", b"bKGD", b"hIST", b"sBIT"}:
            raise ValueError(f"LASTPNG cannot accept {name!r} in pnginfo")
        if name == b"pHYs":
            if dpi or name not in single:
                raise ValueError("supply only one pHYs chunk or dpi")
            if len(data) != 9:
                raise ValueError("pHYs must contain 9 bytes")
            x, y, unit = struct.unpack(">IIB", data)
            if max(x, y) > 0x7fffffff or unit not in (0, 1):
                raise ValueError("invalid pHYs dimensions or unit")
        if name in single:
            single.remove(name)
        elif name not in {b"tEXt", b"iTXt", b"zTXt", b"sPLT"} and not name[1:2].islower():
            continue
        dest = after if name[1:2].islower() and len(chunk) == 3 and chunk[2] else before
        dest.append((name, data))
    if dpi:
        before.append((b"pHYs", struct.pack(">IIB", *(int(v / 0.0254 + 0.5) for v in dpi), 1)))
    if exif := im.encoderinfo.get("exif"):
        if isinstance(exif, Image.Exif):
            exif = exif.tobytes(8)
        before.append((b"eXIf", exif.removeprefix(b"Exif\0\0")))
    return before, after


def _palette_and_transparency(im):
    trns = im.encoderinfo.get("transparency", im.info.get("transparency"))
    if im.mode == "P":
        palette = bytes(im.getpalette() or [0, 0, 0])
        # Pillow also allows pixels beyond the defined palette (opaque black).
        if len(palette) < 768:
            palette = palette.ljust((im.getextrema()[1] + 1) * 3, b"\0")
        entries = len(palette) // 3
        if trns is None:
            if im.palette and im.palette.mode == "RGBA":
                trns = bytes(im.getpalette("RGBA")[3::4])
        elif isinstance(trns, int):
            trns = b"\xff" * max(0, min(255, trns)) + b"\0"
        elif not isinstance(trns, bytes):
            raise ValueError("palette transparency must be an index or bytes")
        return palette, (trns or b"")[:entries]
    if trns is not None:
        if im.mode == "1":
            # Pillow exposes white as either 1 or 255 depending on the release.
            return b"", struct.pack(">H", int(trns != 0))
        if im.mode in ("L", "I;16"):
            return b"", struct.pack(">H", max(0, min(65535, trns)))
        if im.mode == "RGB":
            return b"", struct.pack(">3H", *trns)
        if im.encoderinfo.get("transparency") is not None:
            raise ValueError(f"cannot set transparency for {im.mode}")
    return b"", b""


def save(im, fp, filename):
    layout = _LAYOUTS.get(PIL.__version__)
    if sys.implementation.name != "cpython" or layout is None:
        raise OSError(f"unsupported Pillow ABI: {sys.implementation.name} / Pillow {PIL.__version__}")
    lib = _library()
    formats = {
        "RGB": (lib.LASTPNG_RGB, 8, lib.LASTPNG_RGBX),
        "LA": (lib.LASTPNG_GRAY_ALPHA, 8, lib.LASTPNG_LXXA),
        "RGBA": (lib.LASTPNG_RGBA, 8, lib.LASTPNG_PACKED),
        "L": (lib.LASTPNG_GRAY, 8, lib.LASTPNG_PACKED),
        "P": (lib.LASTPNG_INDEXED, 8, lib.LASTPNG_PACKED),
        "1": (lib.LASTPNG_GRAY, 1, lib.LASTPNG_BILEVEL8),
        "I;16": (lib.LASTPNG_GRAY, 16, lib.LASTPNG_GRAY16_LE),
    }
    if im.mode not in formats:
        raise OSError(f"cannot write mode {im.mode} as LASTPNG")
    color, depth, packing = formats[im.mode]
    if im.encoderinfo.get("bits", depth) != depth:
        raise ValueError("LASTPNG selects the output bit depth automatically")
    level = im.encoderinfo.get("level", 3)
    if not isinstance(level, int) or not 1 <= level <= 6:
        raise ValueError("LASTPNG level must be an integer from 1 to 6")
    icc = im.encoderinfo.get("icc_profile", im.info.get("icc_profile"))
    before, after = _metadata(im, icc)
    palette, trns = _palette_and_transparency(im)
    capsule = im.getim()
    raster = _raster(capsule, layout, im.size)
    config = ffi.new("lastpng_config *", dict(width=im.width, height=im.height, depth=depth,
                     color=color, layout=packing, level=level, preserve_color_space=bool(icc),
                     palette=ffi.from_buffer(palette), palette_len=len(palette),
                     transparency=ffi.from_buffer(trns), transparency_len=len(trns)))
    error = ffi.new("lastpng_error *")
    handle = ffi.new("lastpng_encoder **")
    handle[0] = lib.lastpng_encoder_from_rows(config, raster.image, error)
    if handle[0] == ffi.NULL:
        raise ValueError(ffi.string(error.message).decode())
    try:
        result = lib.lastpng_encoder_output_info(handle[0])
        callback_error = None

        @ffi.callback("lastpng_write_fn", error=-1)
        def write(context, data, size):
            nonlocal callback_error
            try:
                buf = ffi.buffer(data, size)
                # The sink may retain bytes after the native buffer expires.
                # Slice in 64 KiB chunks to avoid copying a whole IDAT at once.
                for start in range(0, size, 65536):
                    # Like Pillow's PNG writer, assume write() accepts all bytes or raises.
                    fp.write(buf[start:start + 65536])
                return 0
            except BaseException as exc:
                callback_error = exc
                return -1

        fp.write(b"\x89PNG\r\n\x1a\n")
        header = struct.pack(">IIBBBBB", result.width, result.height, result.depth, result.color, 0, 0, 0)
        PngImagePlugin.putchunk(fp, b"IHDR", header)
        for name, payload in before:
            PngImagePlugin.putchunk(fp, name, payload)
        if lib.lastpng_encoder_write_image_chunks(handle, write, ffi.NULL, error):
            if callback_error is not None:
                raise callback_error
            raise OSError(ffi.string(error.message).decode())
        for name, payload in after:
            PngImagePlugin.putchunk(fp, name, payload)
        PngImagePlugin.putchunk(fp, b"IEND", b"")
        if hasattr(fp, "flush"):
            fp.flush()
    finally:
        lib.lastpng_encoder_free(handle[0])


Image.register_save("LASTPNG", save)


def register_as_default(encoder=True):
    """Enable Rust PNG decoding and, by default, LastPNG for ordinary PNG saves."""
    Image.register_decoder("lastpng_png", _PngDecoder)
    Image.register_open("PNG", _PngImageFile, PngImagePlugin._accept)
    if encoder:
        Image.register_save("PNG", save)
