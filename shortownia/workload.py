import ctypes
import logging
import os
from ctypes import wintypes
from functools import cache


CPU_TARGET = 38


def worker_threads() -> int:
    return max(1, min(6, (os.cpu_count() or 2) * CPU_TARGET // 100))


class WindowsCpuBudget:
    def __init__(self):
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        self.kernel.CreateJobObjectW.restype = wintypes.HANDLE
        self.kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                                         ctypes.c_void_p, wintypes.DWORD]
        self.kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self.kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        self.kernel.OpenProcess.restype = wintypes.HANDLE
        self.kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self.kernel.GetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_size_t),
                                                       ctypes.POINTER(ctypes.c_size_t)]
        self.kernel.SetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.c_size_t]
        self.job = self.kernel.CreateJobObjectW(None, None)
        # JobObjectCpuRateControlInformation uses hundredths of a percent.
        rate = (wintypes.DWORD * 2)(0x1 | 0x4, CPU_TARGET * 100)
        if self.job and not self.kernel.SetInformationJobObject(self.job, 15, rate, ctypes.sizeof(rate)):
            self.kernel.CloseHandle(self.job)
            self.job = None

    def apply(self, pid: int) -> str | None:
        # PROCESS_SET_QUOTA | PROCESS_TERMINATE | PROCESS_SET_INFORMATION | PROCESS_QUERY_INFORMATION
        handle = self.kernel.OpenProcess(0x701, False, pid)
        if not handle:
            return None
        try:
            if self.job and self.kernel.AssignProcessToJobObject(self.job, handle):
                return "job"
            # Some Windows hosts restrict nested jobs. Children also inherit the fallback affinity.
            process_mask, system_mask = ctypes.c_size_t(), ctypes.c_size_t()
            if self.kernel.GetProcessAffinityMask(handle, ctypes.byref(process_mask), ctypes.byref(system_mask)):
                restricted, available = 0, process_mask.value & system_mask.value
                for _ in range(worker_threads()):
                    lowest = available & -available
                    restricted |= lowest
                    available ^= lowest
                if restricted and self.kernel.SetProcessAffinityMask(handle, restricted):
                    return "affinity"
            return None
        finally:
            self.kernel.CloseHandle(handle)


@cache
def windows_budget():
    return WindowsCpuBudget() if os.name == "nt" else None


def limit_process(pid: int) -> None:
    try:
        budget = windows_budget()
        if budget is not None:
            budget.apply(pid)
    except OSError:
        logging.debug("Windows nie przydzielił limitu CPU dla procesu %s", pid, exc_info=True)
