import io
import struct
import zlib
from unittest.mock import patch

import PIL
import pytest
from PIL import Image, ImageFile, PngImagePlugin

import LastPNGImagePlugin


@pytest.fixture
def rust_decoder():
    with patch.dict(Image.OPEN), patch.dict(Image.DECODERS):
        LastPNGImagePlugin.register_as_default(encoder=False)
        yield


def test_register_as_default_optionally_enables_png_saves(tmp_path):
    source = Image.new("RGB", (3, 2), (12, 34, 56))
    with patch.dict(Image.OPEN), patch.dict(Image.DECODERS), patch.dict(Image.SAVE):
        with patch.object(LastPNGImagePlugin, "_library", wraps=LastPNGImagePlugin._library) as library:
            path = tmp_path / "image.png"
            source.save(path)
            with Image.open(path) as decoded:
                decoded.load()
            library.assert_not_called()
            LastPNGImagePlugin.register_as_default(encoder=False)
            source.save(path)
            library.assert_not_called()
            LastPNGImagePlugin.register_as_default()
            source.save(path)
            library.assert_called_once_with()
            with Image.open(path) as decoded:
                assert decoded.tobytes() == source.tobytes()


@pytest.mark.parametrize("allow_truncated", [False, True])
def test_static_png_uses_rust_unless_truncated_loading_is_enabled(rust_decoder, monkeypatch, allow_truncated):
    source = Image.new("RGB", (3, 2), (12, 34, 56))
    fp = io.BytesIO()
    source.save(fp, format="PNG")
    fp.seek(0)
    monkeypatch.setattr(ImageFile, "LOAD_TRUNCATED_IMAGES", allow_truncated)
    with patch.object(LastPNGImagePlugin, "_library", wraps=LastPNGImagePlugin._library) as library:
        with Image.open(fp) as decoded:
            assert decoded.tobytes() == source.tobytes()
    if allow_truncated:
        library.assert_not_called()
    else:
        library.assert_called_once_with("lastpng_decoder")


@pytest.mark.parametrize("adam7", [False, True])
def test_open_decodes_split_idat_and_reads_trailing_metadata(rust_decoder, adam7):
    # Four grayscale pixels per row. Passes 2, 3 and 5 are empty at this size.
    raw = bytes([0, 1, 0, 3, 0, 2, 4, 0, 5, 6, 7, 8]) if adam7 else bytes(
        [0, 1, 2, 3, 4, 0, 5, 6, 7, 8]
    )
    compressed = zlib.compress(raw)
    fp = io.BytesIO()
    fp.write(b"\x89PNG\r\n\x1a\n")
    for kind, data in [
        (b"IHDR", struct.pack(">IIBBBBB", 4, 2, 8, 0, 0, 0, adam7)),
        (b"IDAT", compressed[:3]), (b"IDAT", compressed[3:]),
        (b"tEXt", b"author\0Ada"), (b"IEND", b""),
    ]:
        PngImagePlugin.putchunk(fp, kind, data)
    fp.seek(0)
    with Image.open(fp) as decoded:
        assert decoded.format == "PNG"
        assert decoded.tobytes() == bytes(range(1, 9))
        assert decoded.info["author"] == "Ada"


def test_open_reports_corrupt_idat_on_load(rust_decoder):
    fp = io.BytesIO()
    Image.new("RGB", (3, 2)).save(fp, format="PNG")
    data = bytearray(fp.getvalue())
    data[data.index(b"IDAT") + 4] = 0
    with Image.open(io.BytesIO(data)) as decoded, pytest.raises(OSError):
        decoded.load()


def test_animated_png_keeps_pillow_frame_seeking(rust_decoder):
    frames = [Image.new("RGBA", (3, 2), color) for color in ("red", "blue")]
    fp = io.BytesIO()
    frames[0].save(fp, format="PNG", save_all=True, append_images=frames[1:])
    fp.seek(0)
    with Image.open(fp) as decoded:
        assert decoded.n_frames == 2
        for i in (0, 1, 0):
            decoded.seek(i)
            assert decoded.tobytes() == frames[i].tobytes()


def encode(image, **options):
    buffer = io.BytesIO()
    image.save(buffer, format="LASTPNG", **options)
    return Image.open(io.BytesIO(buffer.getvalue()))


@pytest.mark.parametrize("mode", ["L", "P", "RGB", "RGBA", "LA"])
def test_multiblock_round_trip(mode):
    previous = Image.core.get_block_size()
    try:
        Image.core.set_block_size(4096)
        source = Image.new(mode, (71, 145))
    finally:
        Image.core.set_block_size(previous)
    if mode == "P":
        source.putpalette(bytes(range(240)))
    for y in range(source.height):
        for x in range(source.width):
            value = 1 + (x * 7 + y * 11) % 79
            pixel = tuple(value + i * 31 for i in range(len(mode)))
            source.putpixel((x, y), pixel if len(mode) > 1 else value)
    with patch.object(Image.Image, "tobytes", side_effect=AssertionError):
        actual = encode(source, level=2)
    assert actual.convert("RGBA").tobytes() == source.convert("RGBA").tobytes()


@pytest.mark.parametrize("level", range(1, 7))
@pytest.mark.parametrize("mode", ["1", "I;16"])
def test_grayscale_sample_depth(mode, level):
    source = Image.new(mode, (9, 12))
    samples = (0, 255) if mode == "1" else (0, 0x1200, 0x1201, 0xff, 0xffff)
    for y in range(source.height):
        for x in range(source.width):
            source.putpixel((x, y), samples[(x + y) % len(samples)])
    key = 255 if mode == "1" else 0x1201
    wire_key = 1 if mode == "1" else key
    buffer = io.BytesIO()
    source.save(buffer, format="LASTPNG", level=level, transparency=key)
    assert b"\x00\x00\x00\x02tRNS" + wire_key.to_bytes(2, "big") in buffer.getvalue()
    buffer.seek(0)
    result = Image.open(buffer)
    assert result.mode == mode
    assert result.tobytes() == source.tobytes()


def test_version_gate_before_pointer_access(monkeypatch):
    monkeypatch.setattr(PIL, "__version__", "13.0.1")
    with patch.object(Image.Image, "getim", side_effect=AssertionError):
        with pytest.raises(OSError, match="unsupported Pillow ABI"):
            encode(Image.new("RGB", (1, 1)))


def test_metadata_and_icc_family():
    source = Image.new("RGB", (2, 2), (9, 9, 9))
    source.info["icc_profile"] = b"profile-payload"
    info = PngImagePlugin.PngInfo()
    info.add_itxt("author", "Ада")
    info.add(b"vpAg", b"before")
    info.add(b"vpBg", b"after", after_idat=True)
    exif = Image.Exif()
    exif[315] = "Ada"
    fp = io.BytesIO()
    source.save(fp, format="LASTPNG", level=1, pnginfo=info, dpi=(96, 72), exif=exif)
    data = fp.getvalue()
    assert data.index(b"vpAg") < data.index(b"IDAT") < data.index(b"vpBg") < data.index(b"IEND")
    fp.seek(0)
    result = Image.open(fp)
    result.load()
    assert result.mode == "RGB"
    assert result.info["icc_profile"] == source.info["icc_profile"]
    assert result.info["author"] == "Ада"
    assert result.info["dpi"] == pytest.approx((96, 72), abs=0.02)
    assert result.getexif()[315] == "Ada"


def test_transparency():
    source = Image.new("P", (2, 1))
    source.putpalette([10, 20, 30, 55, 70, 90, 100, 110], rawmode="RGBA")
    source.putpixel((1, 0), 1)
    assert encode(source).convert("RGBA").tobytes() == source.convert("RGBA").tobytes()
    assert encode(source, transparency=1).info["transparency"] == 1
    rgb = Image.new("RGB", (1, 1), (1, 2, 3))
    assert encode(rgb, transparency=(1, 2, 3)).convert("RGBA").getpixel((0, 0))[3] == 0
    assert encode(Image.new("L", (1, 1), 4), transparency=4).info["transparency"] == 4


@pytest.mark.parametrize("index", [-1, 0, 255, 256])
def test_palette_transparency_index_matches_pillow(index):
    source = Image.frombytes("P", (2, 1), bytes([0, 255]))
    source.putpalette(bytes(range(256)) * 3)
    reference = io.BytesIO()
    source.save(reference, format="PNG", transparency=index)
    reference.seek(0)
    assert encode(source, transparency=index).convert("RGBA").tobytes() == (
        Image.open(reference).convert("RGBA").tobytes()
    )


@pytest.mark.parametrize("unit", [0, 1])
def test_pnginfo_phys_preserves_payload_before_idat(unit):
    info = PngImagePlugin.PngInfo()
    payload = struct.pack(">IIB", 2, 3, unit)
    info.add(b"pHYs", payload, after_idat=True)
    fp = io.BytesIO()
    Image.new("L", (1, 1)).save(fp, format="LASTPNG", pnginfo=info)
    data = fp.getvalue()
    assert data.index(b"IHDR") < data.index(b"pHYs" + payload) < data.index(b"IDAT")
    assert data.count(b"pHYs") == 1


@pytest.mark.parametrize(("payloads", "options"), [
    ([bytes(8)], {}),
    ([bytes(8) + b"\x02"], {}),
    ([struct.pack(">IIB", 2**31, 1, 0)], {}),
    ([bytes(9), bytes(9)], {}),
    ([bytes(9)], {"dpi": (96, 96)}),
])
def test_reject_invalid_or_conflicting_phys_before_output(payloads, options):
    info = PngImagePlugin.PngInfo()
    for payload in payloads:
        info.add(b"pHYs", payload)
    fp = io.BytesIO()
    with pytest.raises(ValueError, match="pHYs"):
        Image.new("L", (1, 1)).save(fp, format="LASTPNG", pnginfo=info, **options)
    assert fp.getvalue() == b""


@pytest.mark.parametrize(("chunk", "option"), [(b"eXIf", "exif"), (b"iCCP", "icc_profile")])
def test_pnginfo_requires_dedicated_metadata_option(chunk, option):
    fp = io.BytesIO()
    info = PngImagePlugin.PngInfo()
    info.add(chunk, b"payload")
    with pytest.raises(ValueError, match=f"{chunk.decode()}.*{option}"):
        Image.new("RGB", (1, 1)).save(fp, format="LASTPNG", pnginfo=info)
    assert fp.getvalue() == b""


def test_reject_representation_chunk_before_output():
    fp = io.BytesIO()
    info = PngImagePlugin.PngInfo()
    info.add(b"hIST", b"\0\0")
    with pytest.raises(ValueError, match="hIST"):
        Image.new("L", (1, 1)).save(fp, format="LASTPNG", pnginfo=info)
    assert fp.getvalue() == b""


def test_output_callback_errors():
    class Broken(io.BytesIO):
        def write(self, data):
            if data == b"IDAT":
                raise BrokenPipeError("from sink")
            return super().write(data)

    with pytest.raises(BrokenPipeError, match="from sink"):
        Image.new("RGB", (1, 1)).save(Broken(), format="LASTPNG")
