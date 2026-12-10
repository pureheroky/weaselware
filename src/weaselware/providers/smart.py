"""Read-only NVMe health log and ATA SMART decoders; no tests or write commands."""

from __future__ import annotations

import base64
import struct
import time
from dataclasses import replace

from ..models import DriveHealth, SmartAttribute
from .inventory import rows
from .storage_io import PhysicalDrive, read_ata_pages

STORAGE_SCRIPT = r"""
$ErrorActionPreference='Stop'
$notes=@()
$osDisks=@()
try { $osDisks=@(Get-Disk -ErrorAction Stop) } catch { }
$buses=@{}
foreach ($disk in $osDisks) {
    try { $buses[[int]$disk.Number]=[int]$disk.CimInstanceProperties['BusType'].Value }
    catch { $notes += "Disk $($disk.Number) connection type could not be read: $($_.Exception.Message)" }
}
$disks=@(Get-CimInstance Win32_DiskDrive | ForEach-Object {
    @{Index=$_.Index; Model=$_.Model; DeviceID=$_.DeviceID; PNPDeviceID=$_.PNPDeviceID;
      BusType=$buses[[int]$_.Index]; InterfaceType=$_.InterfaceType; SerialNumber=$_.SerialNumber}
})
function Read-SmartClass($name) {
    try { @(Get-CimInstance -Namespace root/wmi -ClassName $name -ErrorAction Stop |
        Select-Object InstanceName,Active,PredictFailure,VendorSpecific) }
    catch { $script:notes += "$name is unavailable or access was denied."; @() }
}
$ataStatus=@(Read-SmartClass 'MSStorageDriver_FailurePredictStatus')
$ataData=@(Read-SmartClass 'MSStorageDriver_FailurePredictData')
$ataThresholds=@(Read-SmartClass 'MSStorageDriver_FailurePredictThresholds')
$reliability=@()
try {
    foreach ($disk in $osDisks) {
        try {
            $counter=Get-StorageReliabilityCounter -Disk $disk -ErrorAction Stop
            $reliability += @{number=$disk.Number; temperature=$counter.Temperature;
                hours=$counter.PowerOnHours; wear=$counter.Wear;
                read_errors=$counter.ReadErrorsUncorrected; write_errors=$counter.WriteErrorsUncorrected}
        } catch { }
    }
} catch { $notes += 'Windows storage reliability counters are unavailable.' }
ConvertTo-Json -InputObject @{disks=$disks; status=$ataStatus; data=$ataData;
    thresholds=$ataThresholds; reliability=@($reliability); notes=@($notes)} -Depth 6 -Compress
"""

ATTRIBUTE_NAMES = {
    1: "Read error rate",
    5: "Reallocated units",
    9: "Power-on time (vendor raw)",
    12: "Power cycles",
    187: "Reported uncorrectable errors",
    188: "Command timeout",
    190: "Airflow temperature (vendor raw)",
    194: "Temperature (vendor raw)",
    196: "Reallocation events",
    197: "Pending units",
    198: "Offline uncorrectable units",
    199: "Interface CRC errors",
}


def number(value, *, minimum=0):
    if isinstance(value, bool) or value is None:
        return None
    try:
        result = int(value)
        return result if result >= minimum else None
    except (ValueError, TypeError, OverflowError):
        return None


def parse_nvme_log(data: bytes, key: str, name: str, checked_at: float) -> DriveHealth:
    if len(data) < 512 or not any(data[:512]) or all(value == 255 for value in data[:512]):
        raise ValueError("NVMe SMART log is truncated or empty.")

    def counter(offset):
        return int.from_bytes(data[offset : offset + 16], "little")

    kelvin = int.from_bytes(data[1:3], "little")
    temperature = round(kelvin - 273.15, 2) if 223 <= kelvin <= 523 else None
    flags = data[0]
    messages = (
        (0, "Available spare below threshold"),
        (1, "Temperature threshold exceeded"),
        (2, "Reliability degraded"),
        (3, "Media is read-only"),
        (4, "Volatile memory backup failed"),
        (5, "Persistent memory region is read-only"),
    )
    details = [("Critical warning flags", f"0x{flags:02X}"), ("Spare threshold", f"{data[4]}%")]
    details.extend(("Device warning", text) for bit, text in messages if flags & (1 << bit))
    return DriveHealth(
        key,
        name,
        "NVMe SMART / Windows storage API",
        checked_at,
        passed=flags == 0,
        temperature=temperature,
        critical_warning=flags,
        percentage_used=data[5],
        available_spare=data[3],
        power_on_hours=counter(128),
        media_errors=counter(160),
        unsafe_shutdowns=counter(144),
        bytes_read=counter(32) * 512000,
        bytes_written=counter(48) * 512000,
        details=tuple(details),
    )


def decode_nvme_response(data: bytes) -> bytes:
    if len(data) < 48:
        raise ValueError("NVMe protocol descriptor is truncated.")
    version, size = struct.unpack_from("<II", data)
    protocol, kind, _, _, offset, length, *_ = struct.unpack_from("<10I", data, 8)
    if (
        version < 48
        or size < 48
        or version > len(data)
        or size > len(data)
        or protocol != 3
        or kind != 2
        or offset < 40
        or length < 512
        or 8 + offset + length > len(data)
    ):
        raise ValueError("NVMe protocol descriptor has invalid bounds or type.")
    return data[8 + offset : 8 + offset + 512]


def read_nvme_log(index: int) -> bytes:
    with PhysicalDrive(index) as drive:
        for property_id in (50, 49):  # Device, then adapter/controller scope.
            request = struct.pack("<12I", property_id, 0, 3, 2, 2, 0, 40, 512, 0, 0, 0, 0) + bytes(512)
            try:
                return decode_nvme_response(drive.query(0x2D1400, request))
            except OSError as error:
                if property_id == 49 or getattr(error, "winerror", None) not in {1, 50, 87}:
                    raise


def parse_ata_attributes(data, thresholds=()) -> tuple[SmartAttribute, ...]:
    def page(value):
        try:
            return base64.b64decode(value, validate=True) if isinstance(value, str) else bytes(value or ())
        except (ValueError, TypeError) as error:
            raise ValueError("Invalid ATA SMART byte page.") from error

    data = page(data)
    thresholds = page(thresholds)
    if len(data) < 362 or all(value == 255 for value in data):
        raise ValueError("ATA SMART attribute page is truncated.")
    limits = {
        thresholds[i]: thresholds[i + 1]
        for i in range(2, min(len(thresholds) - 11, 362), 12)
        if thresholds[i]
    }
    result = []
    for offset in range(2, 362, 12):
        identifier = data[offset]
        if not identifier:
            continue
        flags = int.from_bytes(data[offset + 1 : offset + 3], "little")
        current, worst = data[offset + 3 : offset + 5]
        threshold = limits.get(identifier)
        failing = bool(flags & 1 and threshold and current <= threshold)
        result.append(
            SmartAttribute(
                identifier,
                ATTRIBUTE_NAMES.get(identifier, "Vendor attribute"),
                current,
                worst,
                threshold,
                int.from_bytes(data[offset + 5 : offset + 11], "little"),
                failing,
            )
        )
    return tuple(result)


BUS_NAMES = {
    0: "Unknown",
    1: "SCSI",
    3: "ATA",
    7: "USB",
    8: "RAID",
    10: "SAS",
    11: "SATA",
    14: "Virtual",
    15: "Virtual file",
    16: "Storage Spaces",
    17: "NVMe",
}


def smart_unavailable(errors, bus):
    codes = {getattr(error, "winerror", None) for _, error in errors}
    if 5 in codes:
        return (
            "access_denied",
            "Windows denied access to the drive's SMART data. Restart Weaselware as administrator to allow protected disk reads. This is not a reported SMART failure.",
        )
    if codes & {4551, 1260, 577}:
        return (
            "policy_blocked",
            "Windows security policy blocked access to a storage component. Administrator rights do not override this policy. No SMART verdict is available.",
        )
    if 1117 in codes:
        return (
            "io_error",
            "Windows reported an I/O error while reading drive health. Verify your backup and check related storage events. The SMART status could not be determined.",
        )
    if 32 in codes:
        return (
            "busy",
            "Another program or driver is preventing this drive-health read. Try again after the device becomes available.",
        )
    if codes & {1, 50, 87}:
        transport = BUS_NAMES.get(bus, "storage")
        return (
            "unsupported",
            f"The {transport} controller or driver does not expose SMART through the available read methods. Windows health readings are shown where available. This does not mean that the drive has failed.",
        )
    if any(isinstance(error, ValueError) for _, error in errors):
        return (
            "invalid_data",
            "The controller returned incomplete or invalid SMART data. No SMART verdict is available; other Windows readings are shown where available.",
        )
    return (
        "unavailable",
        "SMART is unavailable through this controller. Windows health readings are shown where available. Missing SMART data does not indicate that the drive has failed.",
    )


def assemble_drives(payload, *, nvme_reader=read_nvme_log, ata_reader=read_ata_pages, checked_at=None):
    checked_at = time.time() if checked_at is None else checked_at
    status = {r.get("InstanceName"): r for r in rows(payload, "status")}
    data = {r.get("InstanceName"): r for r in rows(payload, "data")}
    thresholds = {r.get("InstanceName"): r for r in rows(payload, "thresholds")}
    reliability = {number(r.get("number")): r for r in rows(payload, "reliability")}
    results = []
    for disk in rows(payload, "disks")[:32]:
        index = number(disk.get("Index"))
        if index is None:
            continue
        key = f"physical:{index}"
        name = f"Disk {index} · {str(disk.get('Model') or 'Unknown model').strip()}"
        bus = number(disk.get("BusType"))
        health, errors = None, []
        # InterfaceType='SCSI' alone cannot identify NVMe. Use Get-Disk's bus type.
        if bus in {None, 0, 7, 8, 17}:
            try:
                health = parse_nvme_log(nvme_reader(index), key, name, checked_at)
            except (OSError, ValueError) as error:
                errors.append(("NVMe health query", error))
        # Never associate WMI records by list order or a fuzzy model name.
        pnp = str(disk.get("PNPDeviceID") or "").casefold()
        candidates = set(status) | set(data)
        instance = next(
            (v for v in candidates if v and pnp and (v.casefold() == pnp or v.casefold() == pnp + "_0")), None
        )
        state, raw = status.get(instance, {}), data.get(instance, {})
        attributes = ()
        if raw.get("Active") is not False and raw.get("VendorSpecific"):
            try:
                attributes = parse_ata_attributes(
                    raw["VendorSpecific"], thresholds.get(instance, {}).get("VendorSpecific", ())
                )
            except ValueError as error:
                errors.append(("ATA WMI attributes", error))
        predicted = state.get("PredictFailure") if state.get("Active") is True else None
        passed = not predicted if isinstance(predicted, bool) else None
        if health is None and (attributes or isinstance(predicted, bool)):
            health = DriveHealth(
                key, name, "ATA SMART / Windows WMI", checked_at, passed=passed, attributes=attributes
            )
        # WMI often omits the raw ATA page on modern AHCI drivers. Query the drive
        # through its class driver, using only SMART read commands.
        if (health is None or health.source.startswith("ATA") and not health.attributes) and bus in {
            None,
            0,
            1,
            3,
            8,
            11,
        }:
            try:
                page, limits, native_passed, diagnostics = ata_reader(index)
                native_attributes = parse_ata_attributes(page, limits)
                if not native_attributes:
                    raise ValueError("The ATA SMART page contains no attributes.")
                errors.extend(diagnostics)
                health = DriveHealth(
                    key,
                    name,
                    "ATA SMART / Windows ATA pass-through",
                    checked_at,
                    passed=False
                    if passed is False or native_passed is False
                    else native_passed
                    if native_passed is not None
                    else passed,
                    attributes=native_attributes,
                )
            except (OSError, ValueError) as error:
                errors.append(("ATA SMART read", error))
        if health is None:
            availability, message = smart_unavailable(errors, bus)
            health = DriveHealth(
                key, name, "Windows storage reliability", checked_at, availability=availability, error=message
            )
        elif health.attributes:
            overall = False if any(a.failing for a in health.attributes) else health.passed
            health = replace(
                health,
                passed=overall,
                availability="available" if overall is not None else "limited",
                error=""
                if overall is not None
                else "SMART attributes are available, but this controller did not return an overall SMART status.",
            )
        elif health.source.startswith("ATA"):
            health = replace(
                health,
                availability="limited",
                error="Windows exposed the SMART failure predictor but not the raw ATA attribute table.",
            )
        else:
            health = replace(health, availability="available")
        metadata = []
        if bus in BUS_NAMES:
            metadata.append(("Connection", BUS_NAMES[bus]))
        if disk.get("SerialNumber"):
            metadata.append(("Serial number", str(disk["SerialNumber"]).strip()))
        health = replace(
            health,
            details=health.details + tuple(metadata),
            technical_details=tuple(f"{method}: {type(error).__name__}: {error}" for method, error in errors)
            + (("Storage descriptor: " + str(disk["ReaderError"]),) if disk.get("ReaderError") else ()),
        )
        r = reliability.get(index, {})
        if r:
            temp = number(r.get("temperature"))
            details = health.details + tuple(
                (label, str(r[field]))
                for field, label in (
                    ("wear", "Endurance used (Windows, %)"),
                    ("read_errors", "Uncorrected read errors (Windows)"),
                    ("write_errors", "Uncorrected write errors (Windows)"),
                )
                if number(r.get(field)) is not None
            )
            health = replace(
                health,
                uncorrected_read_errors=number(r.get("read_errors")),
                uncorrected_write_errors=number(r.get("write_errors")),
                percentage_used=health.percentage_used
                if health.percentage_used is not None
                else number(r.get("wear")),
                temperature=health.temperature
                if health.temperature is not None
                else (float(temp) if temp is not None and 0 <= temp < 200 else None),
                power_on_hours=health.power_on_hours
                if health.power_on_hours is not None
                else number(r.get("hours")),
                details=details,
            )
        results.append(health)
    return tuple(results)
