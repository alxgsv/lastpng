from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import random
import struct
import tempfile
import unittest
import zlib

from cffi import FFI
import benchmark


ADAPTER = benchmark.BIN / f"imagezero.{benchmark.LIB_EXT}"


@unittest.skipUnless(ADAPTER.exists(), 'build the ImageZero adapter first')
class ImageZeroTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ffi = FFI()
        cls.ffi.cdef('''const char* encoder_version(const char*);
            long long encode_native(const char*,const char*,const unsigned char**,size_t*,void**);
            long long verify_native(const char*,const unsigned char*,size_t);
            void free_native(void*);''')
        cls.library = cls.ffi.dlopen(str(ADAPTER))

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.serial = 0

    def png(self, color, depth, samples, width=1, height=1, palette=None, transparency=None):
        channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color]
        stride = (width * channels * depth + 7) // 8
        self.assertEqual(len(samples), stride * height)
        rows = b''.join(b'\0' + samples[y * stride:(y + 1) * stride] for y in range(height))
        chunks = [(b'IHDR', struct.pack('>IIBBBBB', width, height, depth, color, 0, 0, 0))]
        if palette is not None:
            chunks.append((b'PLTE', palette))
        if transparency is not None:
            chunks.append((b'tRNS', transparency))
        chunks.extend([(b'IDAT', zlib.compress(rows)), (b'IEND', b'')])
        data = b'\x89PNG\r\n\x1a\n' + b''.join(
            struct.pack('>I4s', len(payload), tag) + payload + struct.pack('>I', zlib.crc32(tag + payload))
            for tag, payload in chunks)
        self.serial += 1
        path = self.directory / f'{self.serial}.png'
        path.write_bytes(data)
        return path

    def encode(self, path):
        data = self.ffi.new('const unsigned char**')
        size = self.ffi.new('size_t*')
        owner = self.ffi.new('void**')
        ns = self.library.encode_native(b'default', os.fsencode(path), data, size, owner)
        if ns < 0:
            self.assertEqual(owner[0], self.ffi.NULL)
            return ns, None
        handle = owner[0]
        owned = self.ffi.gc(data[0], lambda pointer: self.library.free_native(handle))
        return ns, self.ffi.buffer(owned, size[0])

    def test_lossless_rgb_conversion_matches_independent_rgb_references(self):
        cases = [
            (2, 8, b'\0' * 3, b'\0' * 3),
            (2, 8, b'\xff' * 3, b'\xff' * 3),
            (2, 8, bytes([17, 34, 51]), bytes([17, 34, 51])),
            (2, 16, bytes([17, 17, 34, 34, 51, 51]), bytes([17, 34, 51])),
            (6, 8, bytes([17, 34, 51, 255]), bytes([17, 34, 51])),
            (6, 16, bytes([17, 17, 34, 34, 51, 51, 255, 255]), bytes([17, 34, 51])),
        ]
        for color, depth, samples, rgb in cases:
            with self.subTest(color=color, depth=depth):
                source = self.png(color, depth, samples)
                reference = self.png(2, 8, rgb)
                ns, data = self.encode(source)
                self.assertGreaterEqual(ns, 0)
                self.assertGreaterEqual(self.library.verify_native(
                    os.fsencode(reference), self.ffi.from_buffer(data), len(data)), 0)

    def test_grayscale_and_palette_inputs_are_unsupported(self):
        for color, depth, samples in [
            (0, 1, b'\x80'),
            (0, 8, b'\x12'),
            (0, 16, b'\x12\x12'),
            (4, 8, bytes([17, 255])),
            (4, 16, bytes([17, 17, 255, 255])),
        ]:
            with self.subTest(color=color, depth=depth):
                self.assertEqual(self.encode(self.png(color, depth, samples)), (-2, None))
        for transparency in (None, b'\0\xff'):
            with self.subTest(transparency=transparency):
                source = self.png(3, 1, b'\x80', palette=bytes([255, 0, 0, 0, 0, 255]),
                                  transparency=transparency)
                self.assertEqual(self.encode(source), (-2, None))

    def test_transparency_and_inexact_16bit_are_unsupported(self):
        for color, depth, samples in [
            (6, 8, bytes([17, 34, 51, 254])),
            (0, 16, bytes([0x12, 0x34])),
            (2, 16, bytes([17, 18, 34, 34, 51, 51])),
            (4, 16, bytes([17, 17, 255, 254])),
        ]:
            with self.subTest(color=color, depth=depth):
                self.assertEqual(self.encode(self.png(color, depth, samples)), (-2, None))
        palette = self.png(3, 1, b'\0', palette=bytes([255, 0, 0, 0, 0, 255]), transparency=b'\0\xff')
        self.assertEqual(self.encode(palette), (-2, None))

    def test_dimensions_beyond_upstream_limit_are_unsupported(self):
        self.assertEqual(self.encode(self.png(2, 8, b'\0' * (16385 * 3), width=16385)), (-2, None))

    def test_verification_rejects_different_pixels_and_dimensions(self):
        source = self.png(2, 8, bytes([17, 34, 51]))
        _, data = self.encode(source)
        for reference in [self.png(2, 8, bytes([17, 34, 52])),
                          self.png(2, 8, bytes([17, 34, 51]) * 2, width=2)]:
            self.assertLess(self.library.verify_native(
                os.fsencode(reference), self.ffi.from_buffer(data), len(data)), 0)

    def test_parallel_calls_preserve_pixels_with_shared_tables(self):
        rng = random.Random(71)
        shapes = [(1, 1), (1, 19), (17, 1), (2, 2), (17, 19), (31, 7), (64, 64), (257, 3)]
        paths = [self.png(2, 8, rng.randbytes(width * height * 3), width=width, height=height)
                 for width, height in shapes]
        def check(path):
            ns, data = self.encode(path)
            self.assertGreaterEqual(ns, 0)
            return self.library.verify_native(os.fsencode(path), self.ffi.from_buffer(data), len(data))
        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(list(pool.map(check, paths)), [0] * len(paths))


if __name__ == '__main__':
    unittest.main()
