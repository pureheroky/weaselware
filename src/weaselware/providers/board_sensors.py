# This Source Code Form is subject to the Mozilla Public License, v. 2.0.
# Register maps adapted from LibreHardwareMonitor Nct677X/IT87XX/LpcPort.
# Copyright LibreHardwareMonitor, Michael Möller and Contributors.
# See assets/hardware/pawnio/MPL-2.0.txt.
"""Monitoring inputs on supported Nuvoton and ITE Super I/O controllers.

No fan/PWM/clock controls are exposed. Index/bank selection and temporary Nuvoton
I/O access are restored under the shared hardware-monitor mutex after each read.
Unassigned thermal/voltage inputs retain their chip labels, not guessed rail names.
"""

from __future__ import annotations

import threading
from contextlib import contextmanager

from ..models import SensorReading
from .pawnio import PawnModule, hardware_mutex

NUVOTON = {
    0xC803: "NCT6791D",
    0xC911: "NCT6792D",
    0xC913: "NCT6792DA",
    0xD121: "NCT6793D",
    0xD352: "NCT6795D",
    0xD423: "NCT6796D",
    0xD42A: "NCT6796-compatible",
    0xD451: "NCT6797D",
    0xD42B: "NCT6798D",
    0xD802: "NCT6799-compatible",
    0xD806: "NCT6701D",
}
ITE = {0x8613, 0x8620, 0x8628, 0x8721, 0x8728, 0x8686, 0x8688, 0x8689}
ISA_MUTEX = r"Global\Access_ISABUS.HTP.Method"


def nuvoton_fan(high, low):
    count = (high << 5) | (low & 31)
    return 0.0 if count == 0x1FFF else 1_350_000 / count if 0x15 <= count < 0x1FFF else None


def ite_fan(low, high):
    count = (high << 8) | low
    return 0.0 if count == 0xFFFF else 1_350_000 / (2 * count) if 0x3F < count < 0xFFFF else None


class BoardChip:
    def __init__(self, module, slot):
        self.module, self.slot = module, slot
        self.port = 0x2E if slot == 0 else 0x4E
        self.style, self.name, self.base, self.identity = "nuvoton", "", 0, 0
        self.active_fans = set()
        module.execute("ioctl_select_slot", (slot,), count=0)

    def out(self, port, value):
        self.module.execute("ioctl_pio_outb", (port, value), count=0)

    def inp(self, port):
        return self.module.execute("ioctl_pio_inb", (port,))[0] & 255

    def cfg_read(self, register):
        return self.module.execute("ioctl_superio_inb", (register,))[0] & 255

    def cfg_write(self, register, value):
        # Only logical-device selection and the temporary monitor-space lock.
        if register not in {7, 0x28}:
            raise ValueError("A motherboard configuration write was rejected.")
        self.module.execute("ioctl_superio_outb", (register, value), count=0)

    @contextmanager
    def config(self, style):
        sequence = (0x87, 0x87) if style == "nuvoton" else (0x87, 1, 0x55, 0x55)
        try:
            for value in sequence:
                self.out(self.port, value)
            yield
        finally:
            if style == "nuvoton":
                self.out(self.port, 0xAA)
            else:
                self.out(self.port, 2)
                self.out(self.port + 1, 2)

    def discover(self):
        styles = ("nuvoton", "ite") if self.slot == 0 else ("nuvoton",)
        for style in styles:
            with self.config(style):
                identity = self.module.execute("ioctl_superio_inw", (0x20,))[0] & 0xFFFF
                name = NUVOTON.get(identity) if style == "nuvoton" else None
                if style == "nuvoton" and identity & 0xFFF0 == 0xC560:
                    name = "NCT6779D"
                if style == "ite" and identity in ITE:
                    name = f"IT{identity:04X}"
                if not name or style == "nuvoton" and identity in ITE:
                    if style == "nuvoton" and identity not in {0, 0xFFFF} and identity not in ITE:
                        return False
                    continue
                previous = self.cfg_read(7)
                try:
                    self.module.execute("ioctl_find_bars", count=0)
                    self.cfg_write(7, 0x0B if style == "nuvoton" else 4)
                    base = self.module.execute("ioctl_superio_inw", (0x60,))[0] & 0xFFFF
                    check = self.module.execute("ioctl_superio_inw", (0x60,))[0] & 0xFFFF
                    if base != check or base < 0x100 or base & 7 or not self.cfg_read(0x30) & 1:
                        continue
                    self.style, self.name, self.base, self.identity = style, name, base, identity
                    return True
                finally:
                    self.cfg_write(7, previous)
        return False

    def read_port_register(self, register):
        self.out(self.base + 5, register)
        return self.inp(self.base + 6)

    def nct_read(self, register):
        self.out(self.base + 5, 0x4E)
        self.out(self.base + 6, (register >> 8) & 255)
        return self.read_port_register(register & 255)

    @contextmanager
    def nct_access(self):
        options = None
        try:
            with self.config("nuvoton"):
                previous = self.cfg_read(7)
                try:
                    self.cfg_write(7, 0x0B)
                    options = self.cfg_read(0x28) if self.name != "NCT6779D" else None
                    if options is not None and options & 16:
                        self.cfg_write(0x28, options & ~16)
                finally:
                    self.cfg_write(7, previous)
            self.out(self.base + 5, 0x4E)
            bank = self.inp(self.base + 6)
            try:
                yield
            finally:
                self.out(self.base + 5, 0x4E)
                self.out(self.base + 6, bank)
        finally:
            if options is not None and options & 16:
                with self.config("nuvoton"):
                    previous = self.cfg_read(7)
                    try:
                        self.cfg_write(7, 0x0B)
                        self.cfg_write(0x28, self.cfg_read(0x28) | 16)
                    finally:
                        self.cfg_write(7, previous)

    def read(self):
        readings = []
        prefix = f"pawnio/board/{self.slot}/{self.identity:04x}"
        source = "PawnIO / Super I/O"

        def add(key, title, kind, value, unit):
            readings.append(
                SensorReading(
                    f"{prefix}/{key}", self.name, title, kind, value, unit, source, group="Motherboard"
                )
            )

        def fan(index, rpm):
            if rpm is None:
                return
            if rpm > 0:
                self.active_fans.add(index)
            if index in self.active_fans:
                add(f"fan/{index}", f"Fan header {index + 1}", "fan", rpm, "RPM")

        if self.style == "nuvoton":
            with self.nct_access():
                if (self.nct_read(0x804F) << 8) | self.nct_read(0x4F) != 0x5CA3:
                    raise ValueError("The motherboard monitor vendor identifier did not match.")
                count = (
                    5
                    if self.name == "NCT6779D"
                    else 7
                    if self.identity in {0xD42A, 0xD451, 0xD42B, 0xD802, 0xD806}
                    else 6
                )
                for index, register in enumerate((0x4B0, 0x4B2, 0x4B4, 0x4B6, 0x4B8, 0x4BA, 0x4CC)):
                    if index >= count:
                        break
                    fan(index, nuvoton_fan(self.nct_read(register), self.nct_read(register + 1)))
                temperatures = (
                    (0x73, 0x74, 0x100),
                    (0x75, 0x76, 0x200),
                    (0x77, 0x78, 0x300),
                    (0x79, 0x7A, 0x800),
                    (0x7B, 0x7C, 0x900),
                    (0x7D, 0x7E, 0xA00),
                )
                seen = set()
                for register, fraction, selector in temperatures:
                    identifier = self.nct_read(selector) & 31
                    if not identifier or identifier in seen:
                        continue
                    seen.add(identifier)
                    raw = self.nct_read(register)
                    value = (raw - 256 if raw >= 128 else raw) + ((self.nct_read(fraction) >> 7) & 1) * 0.5
                    if 0 < value < 125:
                        name = {1: "SYSTIN", 2: "CPUTIN", 16: "PECI input"}.get(
                            identifier, f"Temperature input {identifier}"
                        )
                        # Unassigned inputs are not treated as package temperature
                        # or used to assert that a physical component overheats.
                        add(f"temperature/{identifier}", name, "temperatureinput", value, "°C")
                for index in range(16):
                    if index == 8:  # Do not enable a battery measurement circuit.
                        continue
                    raw = self.nct_read(0x480 + index)
                    if 0 < raw < 255:
                        add(f"voltage/{index}", f"VIN{index} (unscaled input)", "voltage", raw * 0.008, "V")
        else:
            # Only IT8689 in this supported set has multiple monitor banks.
            # Reserved bits on other chips must not be changed.
            bank = self.read_port_register(6) if self.identity == 0x8689 else None
            try:
                if bank is not None:
                    self.out(self.base + 5, 6)
                    self.out(self.base + 6, bank & ~0x60)
                if self.read_port_register(0x58) not in {0x90, 0x7F}:
                    raise ValueError("The ITE monitor vendor identifier did not match.")
                modes = self.read_port_register(0x0C)
                for index, (low, high) in enumerate(
                    zip((0x0D, 0x0E, 0x0F, 0x80, 0x82, 0x4C), (0x18, 0x19, 0x1A, 0x81, 0x83, 0x4D))
                ):
                    if self.identity not in {0x8628, 0x8686, 0x8688, 0x8689} and index >= 5:
                        break
                    if index >= 3 and not modes & (1 << {3: 4, 4: 5, 5: 2}[index]):
                        continue
                    fan(index, ite_fan(self.read_port_register(low), self.read_port_register(high)))
                for index in range(3):
                    raw = self.read_port_register(0x29 + index)
                    if 0 < raw < 125:
                        add(
                            f"temperature/{index}",
                            f"Temperature input {index + 1}",
                            "temperatureinput",
                            float(raw),
                            "°C",
                        )
                for index in range(8):
                    raw = self.read_port_register(0x20 + index)
                    if 0 < raw < 255:
                        add(f"voltage/{index}", f"VIN{index} (unscaled input)", "voltage", raw * 0.012, "V")
            finally:
                if bank is not None:
                    self.out(self.base + 5, 6)
                    self.out(self.base + 6, bank)
        return tuple(readings)


class BoardSensors:
    def __init__(self):
        self._lock = threading.Lock()
        self._chips = None

    def read(self):
        with self._lock:
            if self._chips is None:
                chips = []
                try:
                    for slot in (0, 1):
                        module = PawnModule("LpcIO.bin")
                        try:
                            with hardware_mutex(module.api, ISA_MUTEX):
                                chip = BoardChip(module, slot)
                                found = chip.discover()
                        except Exception:
                            module.close()
                            raise
                        if found:
                            chips.append(chip)
                        else:
                            module.close()
                except Exception:
                    for chip in chips:
                        chip.module.close()
                    raise
                self._chips = chips
            readings, notes = [], []
            for chip in self._chips:
                try:
                    with hardware_mutex(chip.module.api, ISA_MUTEX):
                        readings.extend(chip.read())
                except (OSError, ValueError) as error:
                    notes.append(f"{chip.name}: {error}")
            if not self._chips:
                notes.append(
                    "This motherboard does not expose a supported Nuvoton/ITE controller. CPU, GPU and drive readings are independent."
                )
            return tuple(readings), tuple(notes)

    def close(self):
        with self._lock:
            for chip in self._chips or ():
                chip.module.close()
            self._chips = None
