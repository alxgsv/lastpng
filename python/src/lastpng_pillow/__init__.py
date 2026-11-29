"""Import to register the single-image LASTPNG save format with Pillow."""

from PIL import Image

from .plugin import save

Image.register_save("LASTPNG", save)
