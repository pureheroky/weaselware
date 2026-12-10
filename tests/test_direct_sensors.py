from __future__ import annotations

import ctypes as ct
import struct
import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

import _support  # noqa: F401

from weaselware.models import SensorReading
from weaselware.providers import board_sensors as board
from weaselware.providers import cpu_sensors as cpu
from weaselware.providers import gpu_sensors as gpu
from weaselware.providers import pawnio
from weaselware.providers.sensors import HardwareTelemetry


def windows_error(code):
    error = OSError(f"Windows error {code}")
    error.winerror = code
    return error


def relation(kind, masks):
    data = bytearray(32)
    struct.pack_into("<H", data, 30, len(masks))
    for group, mask in masks:
        value = cpu.GroupAffinity()
        value.Group, value.Mask = group, mask
        data.extend(bytes(value))
    struct.pack_into("<II", data, 0, kind, len(data))
    return bytes(data)


class PawnIOTests(unittest.TestCase):
    def test_bundled_modules_match_pinned_originals(self):
        for name in pawnio.MODULE_HASHES:
            self.assertGreater(len(pawnio.module_bytes(name)), 1000)
        with self.assertRaises(ValueError):
            pawnio.module_bytes("other.bin")
        with patch.object(pawnio, "MODULE_HASHES", {"IntelMSR.bin": "0" * 64}):
            with self.assertRaisesRegex(ValueError, "integrity"):
                pawnio.module_bytes("IntelMSR.bin")

    def test_load_packet_read_only_interface_and_cleanup(self):
        api = Mock()
        api.CreateFileW.return_value = 123
        packets = []

        def ioctl(handle, code, request, length, output, capacity, returned, overlapped):
            packets.append((code, bytes(request)))
            if capacity:
                ct.memmove(output, struct.pack("<Q", 999), 8)
            returned._obj.value = capacity
            return 1

        api.DeviceIoControl.side_effect = ioctl
        module = pawnio.PawnModule("IntelMSR.bin", api=api)
        self.assertEqual(module.read_msr(0x19C), 999)
        self.assertEqual(packets[0][0], pawnio.LOAD_MODULE)
        self.assertEqual(packets[1][1][:32], b"ioctl_read_msr".ljust(32, b"\0"))
        self.assertEqual(struct.unpack_from("<Q", packets[1][1], 32)[0], 0x19C)
        for operation in (
            lambda: module.read_msr(0x150),
            lambda: module.execute("ioctl_write_msr", (0x19C, 0)),
        ):
            with self.assertRaises(ValueError):
                operation()
        module.close()
        module.close()
        api.CloseHandle.assert_called_once_with(123)

    def test_open_vs_module_rejection_and_partial_reads_remain_distinct(self):
        api = Mock()
        with (
            patch.object(pawnio.ct, "WinError", side_effect=windows_error, create=True),
            patch.object(pawnio.ct, "get_last_error", return_value=5, create=True),
        ):
            api.CreateFileW.return_value = ct.c_void_p(-1).value
            with self.assertRaises(OSError) as caught:
                pawnio.PawnModule("IntelMSR.bin", api=api)
            self.assertEqual(caught.exception.hardware_stage, "open")
            api.CreateFileW.return_value = 123
            api.DeviceIoControl.return_value = 0
            with self.assertRaises(OSError) as caught:
                pawnio.PawnModule("IntelMSR.bin", api=api)
            self.assertEqual(caught.exception.hardware_stage, "load")
            api.CloseHandle.assert_called_once_with(123)
        api.reset_mock()
        api.DeviceIoControl.return_value = 1
        module = pawnio.PawnModule("IntelMSR.bin", api=api)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            module.read_msr(0x19C)
        module.close()

    def test_mutex_releases_on_error_and_timeout_never_enters_bus(self):
        api = Mock()
        api.CreateMutexW.return_value = 456
        api.WaitForSingleObject.return_value = 0
        with self.assertRaises(ValueError), pawnio.hardware_mutex(api, board.ISA_MUTEX):
            raise ValueError("read failed")
        api.ReleaseMutex.assert_called_once_with(456)
        api.CloseHandle.assert_called_once_with(456)
        api.reset_mock()
        api.WaitForSingleObject.return_value = 0x102
        with self.assertRaisesRegex(OSError, "busy"), pawnio.hardware_mutex(api, board.ISA_MUTEX):
            self.fail("Timed-out bus was accessed")
        api.ReleaseMutex.assert_not_called()
        api.CloseHandle.assert_called_once_with(456)


class CpuTests(unittest.TestCase):
    def test_intel_requires_valid_dts_and_actual_tjmax(self):
        self.assertEqual(cpu.intel_temperature(100 << 16, (1 << 31) | (35 << 16)), (65, 100))
        self.assertIsNone(cpu.intel_temperature(0, 1 << 31))
        self.assertIsNone(cpu.intel_temperature(100 << 16, 35 << 16))
        self.assertEqual(cpu.intel_temperature((105 << 16) | (8 << 24), 1 << 31), (105, 105))

    def test_amd_temperature_range_and_documented_tctl_offsets(self):
        self.assertEqual(cpu.amd_temperature(640 << 21, "Ryzen 5 7600"), 80)
        self.assertEqual(cpu.amd_temperature(640 << 21, "Ryzen 7 1800X"), 60)
        self.assertEqual(cpu.amd_temperature(640 << 21, "Ryzen 7 2700X"), 70)
        self.assertEqual(cpu.amd_temperature(640 << 21, "Ryzen Threadripper 1950X"), 53)
        self.assertEqual(cpu.amd_temperature((640 << 21) | (1 << 19), "Ryzen 7600"), 31)
        for value in (0, 0xFFFFFFFF, 2047 << 21):
            self.assertIsNone(cpu.amd_temperature(value, "Ryzen 7600"))

    def test_topology_handles_sockets_groups_and_smt_without_duplicating_cores(self):
        data = relation(3, [(0, 15)]) + relation(3, [(1, 3)])
        data += relation(0, [(0, 3)]) + relation(0, [(0, 12)]) + relation(0, [(1, 3)])
        self.assertEqual(cpu.parse_topology(data), (cpu.Core(0, 1, 0), cpu.Core(0, 4, 0), cpu.Core(1, 1, 1)))
        for bad in (b"", b"x", data[:-1], struct.pack("<II", 0, 0)):
            with self.assertRaises(ValueError):
                cpu.parse_topology(bad)

    def test_affinity_is_restored_when_read_fails(self):
        api = Mock()
        calls = []

        def set_affinity(thread, target, previous):
            calls.append((target._obj.Group, target._obj.Mask))
            if previous:
                previous._obj.Group, previous._obj.Mask = 2, 15
            return 1

        api.SetThreadGroupAffinity.side_effect = set_affinity
        with self.assertRaises(ValueError), cpu.on_core(api, cpu.Core(1, 4, 0)):
            raise ValueError("failed reading")
        self.assertEqual(calls, [(1, 4), (2, 15)])

    def test_rapl_first_sample_wrap_and_long_gaps(self):
        reader = cpu.CpuSensors()
        reader._module = Mock()
        reader._module.read_msr.side_effect = [0, 0xFFFFFFFE, 0, 2, 0, 500, 0, 700]
        self.assertIsNone(reader._power(0, 1, 0x606, 0x611))
        self.assertEqual(reader._power(0, 3, 0x606, 0x611), 2)
        self.assertIsNone(reader._power(0, 30, 0x606, 0x611))
        self.assertEqual(reader._power(0, 32, 0x606, 0x611), 100)
        reader.close()

    def test_intel_core_package_and_power_have_real_sources(self):
        reader = cpu.CpuSensors()
        reader._identity = cpu.CpuIdentity("Intel test", "GenuineIntel", 6)
        reader._cores = (cpu.Core(0, 1, 0), cpu.Core(0, 4, 0))
        module = reader._module = Mock()
        registers = {
            0x1A2: 100 << 16,
            0x19C: (1 << 31) | (35 << 16),
            0x1B1: (1 << 31) | (30 << 16),
            0x606: 0,
            0x611: 100,
        }
        module.read_msr.side_effect = registers.__getitem__
        with (
            patch.object(cpu, "on_core", return_value=nullcontext()),
            patch.object(cpu.time, "monotonic", side_effect=[1, 3]),
        ):
            first, notes = reader.read()
            registers[0x611] = 180
            second, notes = reader.read()
        self.assertEqual(notes, ())
        self.assertEqual([s.value for s in first], [65, 70, 65])
        self.assertEqual([s.value for s in second if s.kind == "power"], [40])
        self.assertTrue(all(s.group == "Cpu" and s.source.startswith("PawnIO") for s in second))
        reader.close()


class GpuTests(unittest.TestCase):
    def test_native_struct_sizes_and_units(self):
        self.assertEqual(ct.sizeof(gpu.Adapter), 20)
        self.assertEqual(ct.sizeof(gpu.AdapterName), 2080)
        self.assertEqual(ct.sizeof(gpu.PerfData), 64)
        self.assertEqual(ct.sizeof(gpu.PerfCaps), 40)
        data = gpu.PerfData()
        self.assertEqual(gpu.perf_readings(data, None, "test", "GPU"), ())
        data.temperature_tenths, data.memory_hz, data.power_tenths_percent = 655, 1_500_000_000, 425
        caps = gpu.PerfCaps()
        caps.maximum_fan_rpm = 4000
        readings = gpu.perf_readings(data, caps, "test", "GPU")
        self.assertEqual(
            {s.kind: (s.value, s.unit) for s in readings},
            {"temperature": (65.5, "°C"), "clock": (1500, "MHz"), "fan": (0, "RPM"), "load": (42.5, "%")},
        )

    def test_adapter_handles_close_even_if_enumeration_or_query_fails(self):
        for fail_enumeration in (False, True):
            with self.subTest(fail_enumeration=fail_enumeration):
                reader = gpu.GpuSensors()
                api = reader._api = Mock()

                def enum(request):
                    value = request._obj
                    value.count = 1
                    if value.adapters:
                        value.adapters[0].handle = 88
                        return -1 if fail_enumeration else 0
                    return 0

                api.D3DKMTEnumAdapters2.side_effect = enum
                api.D3DKMTQueryAdapterInfo.side_effect = ValueError("query failed")
                with self.assertRaises((OSError, ValueError)):
                    reader.read()
                self.assertEqual(api.D3DKMTCloseAdapter.call_args.args[0]._obj.handle, 88)

    def test_multiple_adapters_keep_distinct_ids_and_correct_driver_units(self):
        reader = gpu.GpuSensors()
        api = reader._api = Mock()

        def enum(request):
            value = request._obj
            value.count = 2
            if value.adapters:
                for index in range(2):
                    value.adapters[index].handle = 80 + index
                    value.adapters[index].luid.low = index + 10
            return 0

        def query(request):
            value = request._obj
            if value.kind == 8:
                # Windows uses UTF-16 WCHAR, including on non-Windows test hosts.
                name = "Driver GPU\0".encode("utf-16-le")
                ct.memmove(value.data, name, len(name))
            elif value.kind == 62:
                data = gpu.PerfData.from_address(value.data)
                data.temperature_tenths, data.memory_hz = 655, 1_500_000_000
            elif value.kind == 63:
                gpu.PerfCaps.from_address(value.data).maximum_fan_rpm = 4000
            else:
                self.fail(f"Unexpected GPU query type {value.kind}")
            return 0

        api.D3DKMTEnumAdapters2.side_effect = enum
        api.D3DKMTQueryAdapterInfo.side_effect = query
        rows = reader.read()
        temperatures = [s for s in rows if s.kind == "temperature"]
        self.assertEqual([s.value for s in temperatures], [65.5, 65.5])
        self.assertNotEqual(temperatures[0].key, temperatures[1].key)
        self.assertTrue(all(s.device == "Driver GPU" for s in rows))
        self.assertEqual(api.D3DKMTCloseAdapter.call_count, 2)


class BoardTests(unittest.TestCase):
    def test_fan_math_and_missing_unwired_inputs(self):
        self.assertEqual(board.nuvoton_fan(42, 6), 1000)
        self.assertEqual(board.ite_fan(0xA3, 2), 1000)
        self.assertEqual(board.nuvoton_fan(255, 31), 0)
        self.assertEqual(board.ite_fan(255, 255), 0)
        self.assertIsNone(board.nuvoton_fan(0, 0))
        self.assertIsNone(board.ite_fan(0, 0))

    def test_discovery_restores_logical_device_and_exits_config_on_error(self):
        module = Mock()
        module.execute.return_value = (0,)
        chip = board.BoardChip(module, 0)
        writes = []
        chip.out = lambda port, value: writes.append((port, value))
        chip.cfg_read = Mock(return_value=6)
        chip.cfg_write = Mock()

        def execute(operation, values=(), **kwargs):
            if operation == "ioctl_superio_inw":
                return (0xD121,)
            raise OSError("BAR discovery failed")

        module.execute.side_effect = execute
        with self.assertRaises(OSError):
            chip.discover()
        chip.cfg_write.assert_called_with(7, 6)
        self.assertEqual(writes[-1], (0x2E, 0xAA))

    def test_nuvoton_access_restores_bank_and_lock_on_error(self):
        chip = board.BoardChip(Mock(), 0)
        chip.base = 0x290
        cfg = {7: 6, 0x28: 0x31}
        writes = []
        chip.cfg_read = cfg.__getitem__
        chip.cfg_write = lambda register, value: cfg.__setitem__(register, value)
        chip.out = lambda port, value: writes.append((port, value))
        chip.inp = lambda port: 3
        with self.assertRaises(ValueError), chip.nct_access():
            self.assertEqual(cfg, {7: 6, 0x28: 0x21})
            raise ValueError("read failed")
        self.assertEqual(cfg, {7: 6, 0x28: 0x31})
        self.assertIn([(0x295, 0x4E), (0x296, 3)], [writes[i : i + 2] for i in range(len(writes) - 1)])

    def test_generic_inputs_are_not_cpu_temperatures_and_zero_fans_need_prior_rotation(self):
        chip = board.BoardChip(Mock(), 0)
        chip.name, chip.identity = "NCT6793D", 0xD121
        regs = {0x804F: 0x5C, 0x4F: 0xA3, 0x100: 2, 0x73: 64, 0x74: 128, 0x480: 150}
        for register in (0x4B0, 0x4B2, 0x4B4, 0x4B6, 0x4B8, 0x4BA, 0x4CC):
            regs[register], regs[register + 1] = 255, 31
        chip.nct_access = nullcontext
        chip.nct_read = lambda register: regs.get(register, 0)
        first = chip.read()
        self.assertFalse(any(s.kind in {"fan", "temperature"} for s in first))
        self.assertEqual(next(s.value for s in first if s.kind == "temperatureinput"), 64.5)
        self.assertEqual(next(s.value for s in first if s.kind == "voltage"), 1.2)
        regs[0x4B0], regs[0x4B1] = 42, 6
        self.assertEqual([s.value for s in chip.read() if s.kind == "fan"], [1000])
        regs[0x4B0], regs[0x4B1] = 255, 31
        self.assertEqual([s.value for s in chip.read() if s.kind == "fan"], [0])
        with self.assertRaises(ValueError):
            chip.cfg_write(0x30, 0)

    def test_ite_bank_selection_is_limited_to_banked_chip_and_restored_on_failure(self):
        for identity in (0x8689, 0x8620):
            chip = board.BoardChip(Mock(), 0)
            chip.identity, chip.style, chip.base = identity, "ite", 0x290
            writes = []
            chip.out = lambda port, value: writes.append((port, value))
            chip.read_port_register = lambda register: 0x63 if register == 6 else 0  # Invalid vendor.
            with self.assertRaisesRegex(ValueError, "vendor identifier"):
                chip.read()
            self.assertEqual(
                writes, [(0x295, 6), (0x296, 3), (0x295, 6), (0x296, 0x63)] if identity == 0x8689 else []
            )


class DirectIntegrationTests(unittest.TestCase):
    def test_healthy_direct_cpu_avoids_powershell_and_survives_board_failure(self):
        telemetry = HardwareTelemetry(start=False)
        reading = SensorReading(
            "cpu", "CPU", "Package", "temperature", 65, "°C", "PawnIO / Intel DTS", group="Cpu"
        )
        try:
            with (
                patch.object(telemetry._cpu, "read", return_value=((reading,), ())),
                patch.object(telemetry._board, "read", side_effect=ValueError("Unsupported board")),
                patch.object(telemetry._gpu, "read", return_value=()),
                patch.object(telemetry._nvidia, "read", return_value=()),
                patch.object(telemetry._sensor_queries, "run") as powershell,
            ):
                rows, notes = telemetry._compatibility_sensors()
            powershell.assert_not_called()
            self.assertEqual(rows, (reading,))
            self.assertIn("Unsupported board", " ".join(notes))
        finally:
            telemetry.close()

    def test_missing_driver_denied_access_and_rejected_module_give_different_actions(self):
        telemetry = HardwareTelemetry(start=False)
        try:
            for code, stage, expected in (
                (2, "open", "Install sensor driver"),
                (5, "open", "Restart Weaselware as administrator"),
                (5, "load", "rejected a bundled signed sensor module"),
            ):
                error = windows_error(code)
                error.hardware_stage = stage
                with (
                    patch.object(telemetry._cpu, "read", side_effect=error),
                    patch.object(telemetry._board, "read", return_value=((), ())),
                    patch.object(telemetry._gpu, "read", return_value=()),
                    patch.object(telemetry._nvidia, "read", return_value=()),
                    patch.object(telemetry._sensor_queries, "run", return_value={"sensors": []}),
                ):
                    rows, notes = telemetry._compatibility_sensors()
                self.assertEqual(rows, ())
                self.assertIn(expected, " ".join(notes))
        finally:
            telemetry.close()
