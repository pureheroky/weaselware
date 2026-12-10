from __future__ import annotations

import ctypes
import struct
import unittest
from unittest.mock import MagicMock, Mock, patch

import _support  # noqa: F401

from weaselware.providers import smart, storage_io


def windows_error(code):
    error = OSError(f"Windows error {code}")
    error.winerror = code
    return error


def ata_page():
    page = bytearray(512)
    page[0] = 1
    page[2] = 5
    page[3] = 1
    page[5:7] = bytes((100, 100))
    return bytes(page)


def ata_response(feature, *, passed=True):
    request = storage_io.ata_smart_request(feature)
    header = storage_io.AtaPassThrough.from_buffer_copy(request)
    header.CurrentTaskFile[6] = 0x50
    if not passed:
        header.CurrentTaskFile[3:5] = (0xF4, 0x2C)
    return bytes(header) + (ata_page() if feature != 0xDA else b"")


class StorageTransportTests(unittest.TestCase):
    def test_ata_layout_matches_native_pointer_width(self):
        expected = 48 if ctypes.sizeof(ctypes.c_void_p) == 8 else 40
        self.assertEqual(ctypes.sizeof(storage_io.AtaPassThrough), expected)
        self.assertEqual(storage_io.AtaPassThrough.CurrentTaskFile.offset, expected - 8)

    def test_only_read_commands_are_permitted(self):
        for feature in (0xD0, 0xD1, 0xDA):
            request = storage_io.ata_smart_request(feature)
            header = storage_io.AtaPassThrough.from_buffer_copy(request)
            self.assertEqual(header.CurrentTaskFile[0], feature)
            self.assertEqual(header.CurrentTaskFile[6], 0xB0)
            self.assertEqual(tuple(header.CurrentTaskFile[3:5]), (0x4F, 0xC2))
            self.assertFalse(header.AtaFlags & 4, "DATA_OUT must never be set")
            self.assertEqual(header.TimeOutValue, 3)
        for feature in (0xD2, 0xD4, 0xD6, 0xD8, 0xD9, 0xF4):
            with self.assertRaises(ValueError):
                storage_io.ata_smart_request(feature)

    def test_decodes_attributes_and_both_return_status_signatures(self):
        self.assertEqual(storage_io.decode_ata_response(ata_response(0xD0), with_data=True), ata_page())
        self.assertIs(storage_io.decode_ata_response(ata_response(0xDA), with_data=False), True)
        self.assertIs(
            storage_io.decode_ata_response(ata_response(0xDA, passed=False), with_data=False), False
        )
        header = storage_io.AtaPassThrough.from_buffer_copy(ata_response(0xDA))
        header.CurrentTaskFile[3:5] = (0, 0)
        self.assertIsNone(storage_io.decode_ata_response(bytes(header), with_data=False))

    def test_rejects_truncation_empty_data_and_uncompleted_commands(self):
        good = ata_response(0xD0)
        for bad in (b"", good[:-1], storage_io.ata_smart_request(0xD0)):
            with self.assertRaises(ValueError):
                storage_io.decode_ata_response(bad, with_data=True)
        header = storage_io.AtaPassThrough.from_buffer_copy(good)
        header.DataBufferOffset = 1
        with self.assertRaises(ValueError):
            storage_io.decode_ata_response(bytes(header) + ata_page(), with_data=True)
        for flag in (1, 0x20, 0x80, 8):
            header = storage_io.AtaPassThrough.from_buffer_copy(good)
            header.CurrentTaskFile[6] |= flag
            with self.assertRaises(ValueError):
                storage_io.decode_ata_response(bytes(header) + ata_page(), with_data=True)

    def test_native_ata_read_uses_header_only_input_and_closes_handle(self):
        kernel = Mock()
        kernel.CreateFileW.return_value = 321
        commands = []

        def ioctl(handle, code, request, size, output, capacity, returned, overlapped):
            header = storage_io.AtaPassThrough.from_buffer_copy(bytes(request))
            feature = header.CurrentTaskFile[0]
            commands.append(feature)
            self.assertEqual(handle, 321)
            self.assertEqual(code, 0x4D02C)
            self.assertEqual(size, ctypes.sizeof(storage_io.AtaPassThrough))
            response = ata_response(feature)
            ctypes.memmove(output, response, len(response))
            returned._obj.value = len(response)
            return 1

        kernel.DeviceIoControl.side_effect = ioctl
        with (
            patch.object(storage_io.sys, "platform", "win32"),
            patch.object(storage_io.ct, "WinDLL", return_value=kernel, create=True),
        ):
            data, limits, passed, errors = storage_io.read_ata_pages(2)
        self.assertEqual(commands, [0xD0, 0xD1, 0xDA])
        self.assertEqual(data, ata_page())
        self.assertTrue(limits)
        self.assertIs(passed, True)
        self.assertEqual(errors, [])
        self.assertEqual(kernel.CreateFileW.call_args.args[0], r"\\.\PhysicalDrive2")
        self.assertEqual(kernel.CreateFileW.call_args.args[1], 0xC0000000)
        kernel.CloseHandle.assert_called_once_with(321)

    def test_nvme_device_scope_falls_back_to_controller_scope_on_unsupported_query(self):
        drive = MagicMock()
        drive.__enter__.return_value = drive
        log = bytearray(512)
        log[1:3] = (310).to_bytes(2, "little")
        response = struct.pack("<12I", 48, 48, 3, 2, 2, 0, 40, 512, 0, 0, 0, 0) + log
        drive.query.side_effect = [windows_error(1), response]
        with patch.object(smart, "PhysicalDrive", return_value=drive):
            self.assertEqual(smart.read_nvme_log(0), log)
        self.assertEqual(
            [struct.unpack_from("<I", call.args[1])[0] for call in drive.query.call_args_list], [50, 49]
        )
        drive.__exit__.assert_called_once()

    def test_nvme_access_denial_does_not_repeat_the_same_privileged_query(self):
        drive = MagicMock()
        drive.__enter__.return_value = drive
        drive.query.side_effect = windows_error(5)
        with patch.object(smart, "PhysicalDrive", return_value=drive), self.assertRaises(OSError):
            smart.read_nvme_log(0)
        self.assertEqual(drive.query.call_count, 1)

    def test_sata_uses_ata_without_sending_nvme_requests(self):
        payload = {"disks": [{"Index": 0, "BusType": 11, "Model": "SATA SSD"}]}
        ata = Mock(return_value=(ata_page(), b"", True, []))
        nvme = Mock(side_effect=AssertionError("NVMe query sent to SATA"))
        drive = smart.assemble_drives(payload, nvme_reader=nvme, ata_reader=ata, checked_at=1)[0]
        self.assertIs(drive.passed, True)
        self.assertEqual(drive.availability, "available")
        self.assertEqual(len(drive.attributes), 1)
        self.assertIn("ATA pass-through", drive.source)
        self.assertIn(("Connection", "SATA"), drive.details)
        nvme.assert_not_called()
        ata.assert_called_once_with(0)

    def test_known_nvme_never_uses_ata_fallback(self):
        payload = {"disks": [{"Index": 0, "BusType": 17}]}
        ata = Mock()
        drive = smart.assemble_drives(
            payload, nvme_reader=Mock(side_effect=windows_error(1)), ata_reader=ata
        )[0]
        ata.assert_not_called()
        self.assertIsNone(drive.passed)
        self.assertEqual(drive.availability, "unsupported")
        self.assertIn("does not mean that the drive has failed", drive.error)
        self.assertNotIn("Windows error", drive.error)
        self.assertIn("Windows error 1", drive.technical_details[0])

    def test_correct_transport_access_denial_has_actionable_explanation(self):
        payload = {"disks": [{"Index": 0, "BusType": 11}], "reliability": [{"number": 0, "temperature": 38}]}
        drive = smart.assemble_drives(payload, ata_reader=Mock(side_effect=windows_error(5)))[0]
        self.assertEqual(drive.availability, "access_denied")
        self.assertIn("as administrator", drive.error)
        self.assertEqual(drive.temperature, 38)
        self.assertIsNone(drive.passed)

    def test_unknown_ata_return_status_is_not_a_pass(self):
        payload = {"disks": [{"Index": 0, "BusType": 11}]}
        drive = smart.assemble_drives(payload, ata_reader=Mock(return_value=(ata_page(), b"", None, [])))[0]
        self.assertIsNone(drive.passed)
        self.assertEqual(drive.availability, "limited")
        self.assertTrue(drive.attributes)

    def test_native_ata_status_cannot_erase_a_reported_wmi_failure(self):
        payload = {
            "disks": [{"Index": 0, "BusType": 11, "PNPDeviceID": "DEVICE_A"}],
            "status": [{"InstanceName": "DEVICE_A_0", "Active": True, "PredictFailure": True}],
        }
        drive = smart.assemble_drives(payload, ata_reader=Mock(return_value=(ata_page(), b"", True, [])))[0]
        self.assertIs(drive.passed, False)
        self.assertEqual(drive.availability, "available")

    def test_unsupported_and_io_error_are_distinct_from_reported_smart_failure(self):
        for code, expected in ((1, "unsupported"), (1117, "io_error"), (4551, "policy_blocked")):
            with self.subTest(code=code):
                drive = smart.assemble_drives(
                    {"disks": [{"Index": 0, "BusType": 11}]}, ata_reader=Mock(side_effect=windows_error(code))
                )[0]
                self.assertEqual(drive.availability, expected)
                self.assertIsNone(drive.passed)
