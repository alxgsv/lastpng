import subprocess
import sys

import pytest


@pytest.mark.parametrize("order", ["pillow-first", "lastpng-first"])
def test_native_libraries_stay_local_and_coexist_with_pillow(order):
    subprocess.run([sys.executable, "-c", """
import ctypes
import io
import sys
import zlib

def check_pillow():
    from PIL import Image, PngImagePlugin
    image = Image.new("RGBA", (3, 2), (10, 20, 30, 128))
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    with PngImagePlugin.PngImageFile(io.BytesIO(stream.getvalue())) as decoded:
        assert decoded.tobytes() == image.tobytes()
    assert zlib.decompress(zlib.compress(b"Pillow and LastPNG")) == b"Pillow and LastPNG"

if sys.argv[1] == "pillow-first":
    check_pillow()
import LastPNGImagePlugin
LastPNGImagePlugin._library("lastpng")
LastPNGImagePlugin._library("lastpng_decoder")
if sys.platform != "win32":
    symbols = ctypes.CDLL(None)
    assert not hasattr(symbols, "lastpng_encoder_from_rows")
    assert not hasattr(symbols, "lastpng_decode_pillow_rows")
check_pillow()
from PIL import Image
image = Image.new("RGB", (3, 2), (10, 20, 30))
stream = io.BytesIO()
image.save(stream, format="LASTPNG")
LastPNGImagePlugin.register_as_default(encoder=False)
with Image.open(io.BytesIO(stream.getvalue())) as decoded:
    assert decoded.tobytes() == image.tobytes()
check_pillow()
""", order], check=True)
