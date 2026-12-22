"""On Windows, the engine ends with Anki however Anki ends (SPEC §5.1): a job object that kills what is in it once its
last handle is closed, which Windows does for a process that is gone."""

from __future__ import annotations

import ctypes
import logging
import subprocess
from typing import Any

EXTENDED_LIMIT_INFORMATION = 9
KILL_ON_JOB_CLOSE = 0x2000
logger = logging.getLogger(__name__)
_job: int | None = None


class _BasicLimits(ctypes.Structure):
    _fields_ = (
        ("process_time", ctypes.c_int64),
        ("job_time", ctypes.c_int64),
        ("flags", ctypes.c_uint32),
        ("minimum_working_set", ctypes.c_size_t),
        ("maximum_working_set", ctypes.c_size_t),
        ("active_processes", ctypes.c_uint32),
        ("affinity", ctypes.c_size_t),
        ("priority", ctypes.c_uint32),
        ("scheduling", ctypes.c_uint32),
    )


class _ExtendedLimits(ctypes.Structure):
    _fields_ = (
        ("basic", _BasicLimits),
        ("io", ctypes.c_uint64 * 6),
        ("memory", ctypes.c_size_t * 4),
    )


def end_with_this_process(process: subprocess.Popen[Any]) -> None:
    """The engine also ends when its stdin closes, so a failure here is only logged."""
    global _job
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    kernel32.CreateJobObjectW.restype = ctypes.c_void_p
    kernel32.SetInformationJobObject.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32)
    kernel32.AssignProcessToJobObject.argtypes = (ctypes.c_void_p, ctypes.c_void_p)
    if _job is None:
        limits = _ExtendedLimits()
        limits.basic.flags = KILL_ON_JOB_CLOSE
        _job = kernel32.CreateJobObjectW(None, None)  # kept open for as long as Anki runs
        kernel32.SetInformationJobObject(_job, EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits))
    handle = process._handle  # type: ignore[attr-defined]
    if not kernel32.AssignProcessToJobObject(_job, int(handle)):
        logger.warning("the engine is in no job object: error %s", ctypes.get_last_error())  # type: ignore[attr-defined]
