from __future__ import annotations

import ctypes
import os
import platform
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any


def _linux_physical_cores() -> int | None:
    cpuinfo = Path("/proc/cpuinfo")
    if not cpuinfo.exists():
        return None
    pairs: set[tuple[str, str]] = set()
    physical_id: str | None = None
    core_id: str | None = None
    try:
        for raw in cpuinfo.read_text(encoding="utf-8", errors="replace").splitlines() + [""]:
            line = raw.strip()
            if not line:
                if physical_id is not None and core_id is not None:
                    pairs.add((physical_id, core_id))
                physical_id = None
                core_id = None
                continue
            if ":" not in line:
                continue
            key, value = (part.strip() for part in line.split(":", 1))
            if key == "physical id":
                physical_id = value
            elif key == "core id":
                core_id = value
    except OSError:
        return None
    return len(pairs) or None


def _windows_physical_cores() -> int | None:
    command = [
        "powershell",
        "-NoProfile",
        "-Command",
        "(Get-CimInstance Win32_Processor | Measure-Object -Property NumberOfCores -Sum).Sum",
    ]
    try:
        result = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=4,
            check=False,
        )
        if result.returncode == 0:
            value = int(result.stdout.strip())
            return value if value > 0 else None
    except Exception:
        return None
    return None


def _mac_physical_cores() -> int | None:
    try:
        output = subprocess.check_output(
            ["sysctl", "-n", "hw.physicalcpu"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=4,
        )
        value = int(output.strip())
        return value if value > 0 else None
    except Exception:
        return None


def _physical_cores() -> int | None:
    system = platform.system()
    if system == "Linux":
        return _linux_physical_cores()
    if system == "Windows":
        return _windows_physical_cores()
    if system == "Darwin":
        return _mac_physical_cores()
    return None


def _total_memory_bytes() -> int | None:
    system = platform.system()
    if system == "Windows":
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = MEMORYSTATUSEX()
        status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        try:
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return int(status.ullTotalPhys)
        except Exception:
            return None

    if system == "Darwin":
        try:
            output = subprocess.check_output(
                ["sysctl", "-n", "hw.memsize"],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=4,
            )
            return int(output.strip())
        except Exception:
            return None

    try:
        page_size = os.sysconf("SC_PAGE_SIZE")
        pages = os.sysconf("SC_PHYS_PAGES")
        return int(page_size) * int(pages)
    except (AttributeError, ValueError, OSError):
        return None


def collect_machine_profile(storage_path: Path) -> dict[str, Any]:
    storage_path.mkdir(parents=True, exist_ok=True)
    disk = shutil.disk_usage(storage_path)
    return {
        "hostname": socket.gethostname(),
        "platform": platform.platform(),
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "processor": platform.processor() or None,
        "logical_cpu_count": os.cpu_count() or 1,
        "physical_cpu_count": _physical_cores(),
        "total_memory_bytes": _total_memory_bytes(),
        "python_version": platform.python_version(),
        "python_executable": sys.executable,
        "disk_total_bytes": disk.total,
        "disk_free_bytes": disk.free,
    }
