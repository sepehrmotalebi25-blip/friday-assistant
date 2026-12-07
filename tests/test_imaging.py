"""The dependency-free PNG encoder used for screenshots."""
from __future__ import annotations

import struct
import sys
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from friday.actions.screenshot import encode_png


def _chunks(data: bytes) -> list[tuple[bytes, bytes]]:
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    offset = 8
    out: list[tuple[bytes, bytes]] = []
    while offset < len(data):
        length = struct.unpack(">I", data[offset : offset + 4])[0]
        tag = data[offset + 4 : offset + 8]
        payload = data[offset + 8 : offset + 8 + length]
        crc = struct.unpack(">I", data[offset + 8 + length : offset + 12 + length])[0]
        out.append((tag, payload))
        assert crc == zlib.crc32(tag + payload) & 0xFFFFFFFF, f"bad CRC for {tag!r}"
        offset += 12 + length
    return out


class PngTests(unittest.TestCase):
    def test_round_trip_pixels(self) -> None:
        rgb = bytearray(
            [
                255, 0, 0, 0, 255, 0, 0, 0, 255,  # row 0: red green blue
                10, 20, 30, 40, 50, 60, 70, 80, 90,  # row 1
            ]
        )
        png = encode_png(rgb, 3, 2)
        chunks = _chunks(png)
        self.assertEqual([tag for tag, _ in chunks], [b"IHDR", b"IDAT", b"IEND"])

        header = chunks[0][1]
        width, height, depth, colour = struct.unpack(">IIBB", header[:10])
        self.assertEqual((width, height, depth, colour), (3, 2, 8, 2))

        raw = zlib.decompress(chunks[1][1])
        expected = (
            b"\x00" + bytes(rgb[0:9]) + b"\x00" + bytes(rgb[9:18])
        )
        self.assertEqual(raw, expected)

    def test_single_pixel(self) -> None:
        png = encode_png(bytearray([1, 2, 3]), 1, 1)
        raw = zlib.decompress(_chunks(png)[1][1])
        self.assertEqual(raw, b"\x00\x01\x02\x03")


if __name__ == "__main__":
    unittest.main()
