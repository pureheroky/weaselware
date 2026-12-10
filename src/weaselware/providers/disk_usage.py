"""Manual, metadata-only directory accounting. No traversal runs in the Qt process."""

from __future__ import annotations

import ctypes
import heapq
import os
import stat
import sys
import time
from dataclasses import dataclass, field

import psutil


@dataclass(frozen=True, slots=True)
class FolderUsage:
    path: str
    allocated: int
    logical: int
    files: int
    folders: int
    omitted: int = 0
    partial: bool = False


@dataclass(frozen=True, slots=True)
class UsageSnapshot:
    roots: tuple[str, ...]
    state: str
    elapsed: float
    current: str
    allocated: int
    logical: int
    files: int
    folders: int
    skipped: int
    unmeasured: int
    duplicates: int
    by_allocated: tuple[FolderUsage, ...]
    by_logical: tuple[FolderUsage, ...]
    issues: tuple[str, ...]


class FileStandardInfo(ctypes.Structure):
    _fields_ = [
        ("allocation", ctypes.c_int64),
        ("end", ctypes.c_int64),
        ("links", ctypes.c_uint32),
        ("deleting", ctypes.c_ubyte),
        ("directory", ctypes.c_ubyte),
    ]


class FileCompressionInfo(ctypes.Structure):
    _fields_ = [
        ("compressed_size", ctypes.c_int64),
        ("format", ctypes.c_uint16),
        ("unit_shift", ctypes.c_ubyte),
        ("chunk_shift", ctypes.c_ubyte),
        ("cluster_shift", ctypes.c_ubyte),
        ("reserved", ctypes.c_ubyte * 3),
    ]


class FileIdInfo(ctypes.Structure):
    _fields_ = [("volume", ctypes.c_uint64), ("identifier", ctypes.c_ubyte * 16)]


class WindowsAllocation:
    """Read allocation and hard-link identity with FILE_READ_ATTRIBUTES only."""

    def __init__(self):
        from ctypes import wintypes

        self.api = ctypes.WinDLL("kernel32", use_last_error=True)
        self.api.CreateFileW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.HANDLE,
        ]
        self.api.CreateFileW.restype = wintypes.HANDLE
        self.api.GetFileInformationByHandleEx.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        self.api.GetFileInformationByHandleEx.restype = wintypes.BOOL
        self.api.CloseHandle.argtypes = [wintypes.HANDLE]
        self.api.CloseHandle.restype = wintypes.BOOL

    def __call__(self, path, metadata):
        absolute = os.path.abspath(path)
        if not absolute.startswith("\\\\?\\"):
            absolute = "\\\\?\\UNC\\" + absolute[2:] if absolute.startswith("\\\\") else "\\\\?\\" + absolute
        # Share read/write/delete; do not recall offline files or follow a reparse point.
        handle = self.api.CreateFileW(absolute, 0x80, 7, None, 3, 0x00200000 | 0x00100000, None)
        if handle == ctypes.c_void_p(-1).value or handle is None:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            standard = self._query(handle, 1, FileStandardInfo)
            if standard.directory or standard.deleting:
                raise OSError("The entry changed or is being deleted")
            allocated = standard.allocation
            if metadata.st_file_attributes & (0x800 | 0x200):  # compressed / sparse
                allocated = self._query(handle, 8, FileCompressionInfo).compressed_size
            identity = None
            if standard.links > 1:
                info = self._query(handle, 18, FileIdInfo)
                identity = (info.volume, bytes(info.identifier))
            if allocated < 0:
                raise OSError("Windows returned a negative allocation size")
            return allocated, identity
        finally:
            self.api.CloseHandle(handle)

    def _query(self, handle, kind, structure):
        info = structure()
        if not self.api.GetFileInformationByHandleEx(handle, kind, ctypes.byref(info), ctypes.sizeof(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        return info


def file_allocation(path, metadata):
    identity = (metadata.st_dev, metadata.st_ino) if metadata.st_nlink > 1 else None
    return metadata.st_blocks * 512, identity


def local_roots():
    """Fixed local volumes only. Explicit folder choices may use other volumes."""
    partitions = psutil.disk_partitions(all=False)
    if sys.platform == "win32":
        from ctypes import wintypes

        api = ctypes.WinDLL("kernel32", use_last_error=True)
        api.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
        api.GetDriveTypeW.restype = wintypes.UINT
        api.GetVolumeNameForVolumeMountPointW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
        api.GetVolumeNameForVolumeMountPointW.restype = wintypes.BOOL
        roots, seen = [], set()
        for partition in partitions:
            root = partition.mountpoint
            if api.GetDriveTypeW(root) != 3:
                continue
            name = ctypes.create_unicode_buffer(1024)
            found = api.GetVolumeNameForVolumeMountPointW(root, name, len(name))
            identity = name.value if found else os.path.normcase(root)
            if identity not in seen:
                seen.add(identity)
                roots.append(root)
        return tuple(roots)
    remote = {"nfs", "nfs4", "cifs", "smbfs", "sshfs", "9p", "autofs"}
    return tuple(p.mountpoint for p in partitions if p.fstype not in remote) or ("/",)


def normalize_roots(roots):
    result = []
    paths = {}
    for path in roots:
        absolute = os.path.abspath(os.fspath(path))
        paths.setdefault(os.path.normcase(absolute), absolute)
    for path in sorted(paths.values(), key=len):
        if not any(
            os.path.commonpath((parent, path)) == parent
            for parent in result
            if os.path.splitdrive(parent)[0] == os.path.splitdrive(path)[0]
        ):
            result.append(path)
    return tuple(result)


@dataclass
class _Frame:
    path: str
    iterator: object
    allocated: int = 0
    logical: int = 0
    files: int = 0
    folders: int = 0
    omitted: int = 0


@dataclass
class _Totals:
    allocated: int = 0
    logical: int = 0
    files: int = 0
    folders: int = 0
    skipped: int = 0
    unmeasured: int = 0
    duplicates: int = 0
    issues: list[str] = field(default_factory=list)


def scan_directories(roots, publish, cancel, paused, *, allocation=None, limit=100, clock=time.monotonic):
    """Iterative traversal, bounded rankings/IPC, cooperative pause and cancellation."""
    roots = normalize_roots(roots)
    if not roots:
        raise ValueError("No local fixed drives were found. Choose a folder to scan.")
    allocation = allocation or (WindowsAllocation() if sys.platform == "win32" else file_allocation)
    total = _Totals()
    heaps = ([], [])
    identities = set()
    directories = set()
    started = clock()
    sent = -float("inf")
    current = ""

    def report(state, force=False):
        nonlocal sent
        now = clock()
        if not force and now - sent < 0.25:
            return
        sent = now
        publish(
            UsageSnapshot(
                roots,
                state,
                now - started,
                current,
                total.allocated,
                total.logical,
                total.files,
                total.folders,
                total.skipped,
                total.unmeasured,
                total.duplicates,
                tuple(item[2] for item in sorted(heaps[0], reverse=True)),
                tuple(item[2] for item in sorted(heaps[1], reverse=True)),
                tuple(total.issues),
            )
        )

    def checkpoint():
        while paused.is_set() and not cancel.is_set():
            report("paused")
            cancel.wait(0.05)
        report("scanning")
        return not cancel.is_set()

    def issue(path, error):
        if len(total.issues) < 20:
            total.issues.append(f"{path}\n{error}")

    def excluded(metadata):
        # No junctions, symbolic links, reparse points or cloud/offline recalls.
        return stat.S_ISLNK(metadata.st_mode) or bool(
            getattr(metadata, "st_file_attributes", 0) & (0x400 | 0x1000 | 0x40000 | 0x400000)
        )

    def push(path, root_device):
        metadata = os.stat(path, follow_symlinks=False)
        if excluded(metadata) or (sys.platform != "win32" and metadata.st_dev != root_device):
            total.skipped += 1
            return None
        if not stat.S_ISDIR(metadata.st_mode):
            raise NotADirectoryError(path)
        identity = (metadata.st_dev, metadata.st_ino)
        if metadata.st_ino and identity in directories:
            total.skipped += 1
            return None
        iterator = os.scandir(path)
        if metadata.st_ino:
            directories.add(identity)
        return _Frame(path, iterator)

    def finish(stack, interrupted):
        frame = stack.pop()
        frame.iterator.close()
        if stack:
            parent = stack[-1]
            parent.allocated += frame.allocated
            parent.logical += frame.logical
            parent.files += frame.files
            parent.folders += frame.folders + 1
            parent.omitted += frame.omitted
            record = FolderUsage(
                frame.path,
                frame.allocated,
                frame.logical,
                frame.files,
                frame.folders,
                frame.omitted,
                interrupted or bool(frame.omitted),
            )
            for heap, value in zip(heaps, (record.allocated, record.logical)):
                item = (value, record.path, record)
                if len(heap) < limit:
                    heapq.heappush(heap, item)
                elif item[:2] > heap[0][:2]:
                    heapq.heapreplace(heap, item)

    report("scanning", True)
    for root in roots:
        if not checkpoint():
            break
        stack = []
        current = root
        try:
            root_device = os.stat(root, follow_symlinks=False).st_dev
            first = push(root, root_device)
            if first is None:
                continue
            stack.append(first)
            while stack and checkpoint():
                frame = stack[-1]
                current = frame.path
                try:
                    entry = next(frame.iterator)
                except StopIteration:
                    finish(stack, False)
                    continue
                except OSError as error:
                    total.unmeasured += 1
                    frame.omitted += 1
                    issue(frame.path, error)
                    finish(stack, False)
                    continue
                try:
                    metadata = entry.stat(follow_symlinks=False)
                    if excluded(metadata):
                        total.skipped += 1
                        frame.omitted += 1
                    elif stat.S_ISDIR(metadata.st_mode):
                        child = push(entry.path, root_device)
                        if child is None:
                            frame.omitted += 1
                        else:
                            stack.append(child)
                            total.folders += 1
                    elif stat.S_ISREG(metadata.st_mode):
                        total.files += 1
                        frame.files += 1
                        total.logical += metadata.st_size
                        frame.logical += metadata.st_size
                        allocated, identity = allocation(entry.path, metadata)
                        if identity is not None and identity in identities:
                            total.duplicates += 1
                        else:
                            if identity is not None:
                                identities.add(identity)
                            total.allocated += allocated
                            frame.allocated += allocated
                    else:
                        total.skipped += 1
                        frame.omitted += 1
                except OSError as error:
                    total.unmeasured += 1
                    frame.omitted += 1
                    issue(entry.path, error)
        except OSError as error:
            total.unmeasured += 1
            issue(root, error)
        finally:
            while stack:
                finish(stack, True)
    state = (
        "cancelled" if cancel.is_set() else "partial" if total.skipped or total.unmeasured else "completed"
    )
    report(state, True)
