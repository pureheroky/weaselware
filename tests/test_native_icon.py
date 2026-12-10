from __future__ import annotations

import ctypes
import os
import unittest
from pathlib import Path

import _support  # noqa: F401

from weaselware.ui.brand import ICON_SIZES


class BitmapHeader(ctypes.Structure):
    _fields_ = [
        ("size", ctypes.c_uint32),
        ("width", ctypes.c_int32),
        ("height", ctypes.c_int32),
        ("planes", ctypes.c_uint16),
        ("bits", ctypes.c_uint16),
        ("compression", ctypes.c_uint32),
        ("image_size", ctypes.c_uint32),
        ("xppm", ctypes.c_int32),
        ("yppm", ctypes.c_int32),
        ("colors", ctypes.c_uint32),
        ("important", ctypes.c_uint32),
    ]


class BitmapInfo(ctypes.Structure):
    _fields_ = [("header", BitmapHeader), ("colors", ctypes.c_uint32 * 1)]


@unittest.skipUnless(os.name == "nt", "Native icon compositing requires Windows")
class NativeIconTests(unittest.TestCase):
    def test_windows_composites_the_ico_without_a_tile_on_light_and_dark_surfaces(self):
        user = ctypes.WinDLL("user32", use_last_error=True)
        gdi = ctypes.WinDLL("gdi32", use_last_error=True)
        handle = ctypes.c_void_p
        user.LoadImageW.argtypes = [
            handle,
            ctypes.c_wchar_p,
            ctypes.c_uint,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
        ]
        user.LoadImageW.restype = handle
        user.DrawIconEx.argtypes = [
            handle,
            ctypes.c_int,
            ctypes.c_int,
            handle,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
            handle,
            ctypes.c_uint,
        ]
        user.DrawIconEx.restype = ctypes.c_int
        user.DestroyIcon.argtypes = [handle]
        user.DestroyIcon.restype = ctypes.c_int
        gdi.CreateCompatibleDC.argtypes = [handle]
        gdi.CreateCompatibleDC.restype = handle
        gdi.CreateDIBSection.argtypes = [
            handle,
            ctypes.POINTER(BitmapInfo),
            ctypes.c_uint,
            ctypes.POINTER(handle),
            handle,
            ctypes.c_uint32,
        ]
        gdi.CreateDIBSection.restype = handle
        gdi.SelectObject.argtypes = [handle, handle]
        gdi.SelectObject.restype = handle
        gdi.DeleteObject.argtypes = [handle]
        gdi.DeleteObject.restype = ctypes.c_int
        gdi.DeleteDC.argtypes = [handle]
        gdi.DeleteDC.restype = ctypes.c_int
        gdi.GdiFlush.argtypes = []
        gdi.GdiFlush.restype = ctypes.c_int
        path = Path(__file__).resolve().parents[1] / "src/weaselware/assets/weaselware.ico"
        for size in ICON_SIZES:
            for background in (0xFF202124, 0xFFF2F3F5):
                with self.subTest(size=size, background=hex(background)):
                    native = dc = bitmap = previous = None
                    try:
                        native = user.LoadImageW(None, str(path), 1, size, size, 0x10)
                        self.assertTrue(native, "Windows could not load the ICO")
                        dc = gdi.CreateCompatibleDC(None)
                        self.assertTrue(dc)
                        info = BitmapInfo()
                        info.header = BitmapHeader(
                            size=ctypes.sizeof(BitmapHeader), width=size, height=-size, planes=1, bits=32
                        )
                        bits = handle()
                        bitmap = gdi.CreateDIBSection(dc, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
                        self.assertTrue(bitmap)
                        self.assertTrue(bits.value)
                        previous = gdi.SelectObject(dc, bitmap)
                        self.assertTrue(previous)
                        self.assertNotEqual(previous, handle(-1).value)
                        data = background.to_bytes(4, "little") * (size * size)
                        ctypes.memmove(bits, data, len(data))
                        self.assertTrue(user.DrawIconEx(dc, 0, 0, native, size, size, 0, None, 3))
                        self.assertTrue(gdi.GdiFlush())
                        pixels = (ctypes.c_uint32 * (size * size)).from_address(bits.value)
                        for x, y in ((0, 0), (size - 1, 0), (0, size - 1), (0, size // 2)):
                            self.assertEqual(pixels[y * size + x] & 0xFFFFFF, background & 0xFFFFFF)
                        self.assertNotEqual(
                            pixels[(size // 2) * size + size // 2] & 0xFFFFFF, background & 0xFFFFFF
                        )
                    finally:
                        if previous and previous != handle(-1).value:
                            gdi.SelectObject(dc, previous)
                        if bitmap:
                            gdi.DeleteObject(bitmap)
                        if dc:
                            gdi.DeleteDC(dc)
                        if native:
                            user.DestroyIcon(native)
