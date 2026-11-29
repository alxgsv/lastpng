import io
from unittest.mock import patch

import PIL
import pytest
from PIL import Image, PngImagePlugin

import LastPNGImagePlugin  # noqa: F401 -- registers LASTPNG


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
