from __future__ import annotations


def size(value: float | int | None, *, rate: bool = False) -> str:
    if value is None:
        return "—"
    number = max(0.0, float(value))
    units = ("B", "KiB", "MiB", "GiB", "TiB")
    for unit in units:
        if number < 1024 or unit == units[-1]:
            precision = 0 if unit == "B" or number >= 100 else 1
            return f"{number:.{precision}f} {unit}" + ("/s" if rate else "")
        number /= 1024
    return "—"


def percent(value: float | None) -> str:
    return "—" if value is None else f"{value:.1f}%"


def number(value: float | None, suffix: str = "", digits: int = 1) -> str:
    return "—" if value is None else f"{value:.{digits}f}{suffix}"


def duration(seconds: float) -> str:
    minutes = int(max(0, seconds)) // 60
    hours, minutes = divmod(minutes, 60)
    days, hours = divmod(hours, 24)
    return (f"{days}d " if days else "") + f"{hours:02}:{minutes:02}"
