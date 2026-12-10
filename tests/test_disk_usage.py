from __future__ import annotations

import ctypes
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import _support  # noqa: F401

from weaselware.providers.disk_usage import (
    FileCompressionInfo,
    FileIdInfo,
    FileStandardInfo,
    WindowsAllocation,
    normalize_roots,
    scan_directories,
)


class DiskUsageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.cancel = threading.Event()
        self.paused = threading.Event()

    def tearDown(self):
        self.temp.cleanup()

    def scan(self, **kwargs):
        frames = []
        scan_directories((str(self.root),), frames.append, self.cancel, self.paused, **kwargs)
        return frames[-1]

    def write(self, name, size):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * size)
        return path

    def test_nested_totals_and_independent_top_rankings(self):
        self.write("games/cache/a", 900)
        self.write("games/b", 100)
        self.write("archives/c", 2000)
        self.write("root-file", 17)
        result = self.scan(allocation=lambda path, metadata: (8000 if Path(path).name == "a" else 1000, None))
        self.assertEqual(
            (result.files, result.folders, result.logical, result.allocated), (4, 3, 3017, 11000)
        )
        folders = {Path(row.path).relative_to(self.root).as_posix(): row for row in result.by_allocated}
        self.assertEqual(folders["games"].allocated, 9000)
        self.assertEqual(folders["games"].logical, 1000)
        self.assertEqual(folders["games"].files, 2)
        self.assertEqual(folders["games"].folders, 1)
        self.assertTrue(result.by_allocated[0].path.endswith("games"))
        self.assertTrue(result.by_logical[0].path.endswith("archives"))
        self.assertNotIn(str(self.root), {row.path for row in result.by_allocated})
        self.assertEqual(result.state, "completed")

    @unittest.skipIf(os.name == "nt", "POSIX allocation fixture")
    def test_hard_links_count_allocation_once_and_logical_bytes_at_each_path(self):
        first = self.write("one/file", 12000)
        (self.root / "two").mkdir()
        os.link(first, self.root / "two" / "same-file")
        result = self.scan()
        self.assertEqual(result.logical, 24000)
        self.assertEqual(result.allocated, first.stat().st_blocks * 512)
        self.assertEqual(result.duplicates, 1)
        self.assertEqual(sum(row.allocated for row in result.by_allocated), result.allocated)

    @unittest.skipIf(os.name == "nt", "POSIX sparse fixture")
    def test_sparse_file_is_not_reported_as_full_allocation(self):
        file = self.root / "sparse" / "file"
        file.parent.mkdir()
        with file.open("wb") as stream:
            stream.seek(32 * 1024 * 1024)
            stream.write(b"x")
        result = self.scan()
        self.assertEqual(result.logical, file.stat().st_size)
        self.assertLess(result.allocated, result.logical)

    def test_links_do_not_recurse_or_duplicate_bytes(self):
        self.write("real/a", 123)
        try:
            (self.root / "real" / "loop").symlink_to(self.root, target_is_directory=True)
        except OSError:
            self.skipTest("Creating symbolic links is unavailable")
        result = self.scan()
        self.assertEqual(result.files, 1)
        self.assertEqual(result.skipped, 1)
        self.assertEqual(result.state, "partial")
        self.assertTrue(result.by_allocated[0].partial)

    def test_access_failure_retains_logical_size_and_marks_allocation_partial(self):
        self.write("locked/a", 300)
        result = self.scan(allocation=Mock(side_effect=PermissionError("Access denied")))
        self.assertEqual((result.logical, result.allocated, result.unmeasured), (300, 0, 1))
        self.assertTrue(result.by_allocated[0].partial)
        self.assertIn("Access denied", result.issues[0])

    def test_cancel_keeps_partial_ancestors_and_closes_directory_iterators(self):
        for index in range(10):
            self.write(f"folder/subfolder/{index}", 10)

        def allocation(path, metadata):
            self.cancel.set()
            return 4096, None

        original = os.scandir
        opened = []

        class Tracked:
            def __init__(self, path):
                self.inner = original(path)
                self.closed = False
                opened.append(self)

            def __next__(self):
                return next(self.inner)

            def close(self):
                self.closed = True
                self.inner.close()

        with patch("weaselware.providers.disk_usage.os.scandir", Tracked):
            result = self.scan(allocation=allocation)
        self.assertEqual(result.state, "cancelled")
        self.assertEqual(result.files, 1)
        self.assertEqual(len(result.by_allocated), 2)
        self.assertTrue(all(row.partial for row in result.by_allocated))
        self.assertTrue(all(item.closed for item in opened))

    def test_pause_blocks_traversal_and_resume_finishes(self):
        self.write("folder/file", 200)
        self.paused.set()
        frames = []
        thread = threading.Thread(
            target=scan_directories, args=((str(self.root),), frames.append, self.cancel, self.paused)
        )
        thread.start()
        try:
            deadline = time.monotonic() + 2
            while not any(frame.state == "paused" for frame in frames) and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertTrue(any(frame.state == "paused" for frame in frames))
            self.assertEqual(frames[-1].files, 0)
        finally:
            self.paused.clear()
            thread.join(3)
            self.cancel.set()
        self.assertFalse(thread.is_alive())
        self.assertEqual(frames[-1].state, "completed")
        self.assertEqual(frames[-1].files, 1)

    def test_rankings_and_diagnostics_are_bounded(self):
        for index in range(130):
            self.write(f"folder-{index}/file", index)
        result = self.scan(allocation=Mock(side_effect=PermissionError("denied")))
        self.assertEqual(len(result.by_logical), 100)
        self.assertEqual(len(result.issues), 20)
        self.assertEqual(result.unmeasured, 130)

    def test_overlapping_scopes_are_counted_once(self):
        self.assertEqual(
            normalize_roots((str(self.root), str(self.root / "child"), str(self.root))), (str(self.root),)
        )

    def test_windows_metadata_handles_are_read_only_and_always_closed(self):
        reader = WindowsAllocation.__new__(WindowsAllocation)
        reader.api = Mock()
        reader.api.CreateFileW.return_value = 123
        standard = FileStandardInfo()
        standard.allocation, standard.links = 8192, 2
        compression = FileCompressionInfo()
        compression.compressed_size = 4096
        identity = FileIdInfo()
        identity.volume, identity.identifier[0] = 17, 7
        reader._query = Mock(side_effect=(standard, compression, identity))
        allocated, key = reader(str(self.root / "file"), SimpleNamespace(st_file_attributes=0x200))
        self.assertEqual(allocated, 4096)
        self.assertEqual(key, (17, b"\x07" + b"\0" * 15))
        args = reader.api.CreateFileW.call_args.args
        self.assertEqual(args[1:3], (0x80, 7))
        self.assertEqual(args[4:6], (3, 0x00200000 | 0x00100000))
        reader.api.CloseHandle.assert_called_once_with(123)
        reader.api.CloseHandle.reset_mock()
        reader._query = Mock(side_effect=PermissionError("metadata denied"))
        with self.assertRaises(PermissionError):
            reader(str(self.root / "file"), SimpleNamespace(st_file_attributes=0))
        reader.api.CloseHandle.assert_called_once_with(123)
        self.assertEqual(
            (ctypes.sizeof(FileStandardInfo), ctypes.sizeof(FileCompressionInfo), ctypes.sizeof(FileIdInfo)),
            (24, 16, 24),
        )
