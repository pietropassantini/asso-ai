"""Native containment of the isolated worker (ADR-0007, review B2/B4).

:func:`apply_containment` runs **inside** the spawned worker, after the
interpreter, NumPy, ONNX and ONNX Runtime are imported and **before** any
model byte is read. It returns the facts actually enforced; with
``IsolationPolicy.strict`` (the default for validation and tournaments) it
fails closed (:class:`IsolationUnavailable`) unless both a native no-network
boundary and a memory limit are in force.

Linux (x86_64, aarch64):

- seccomp-BPF filter installed through the ``seccomp(2)`` syscall with
  ``SECCOMP_FILTER_FLAG_TSYNC`` (after ``PR_SET_NO_NEW_PRIVS``): the filter
  is synchronized across the **entire worker thread group**, including the
  threads that NumPy/ONNX/ORT created at import time — a plain per-thread
  install would leave those unprotected (review re-check B4).
  ``socket()`` for any family other than ``AF_UNIX`` and ``io_uring_setup``
  fail with ``EACCES``; ``execve``/``execveat`` fail with ``EACCES``; the
  x32 ABI and foreign architectures kill the process. The pre-opened
  ``AF_UNIX`` pipe to the parent keeps working; no internet/netlink/packet
  socket can be created by Python *or* native code, on the main thread or
  on any worker thread. If thread synchronization cannot be established
  the install fails and strict containment fails closed;
- CPU affinity is pinned on **every existing thread** of the worker
  (``sched_setaffinity`` per TID; threads created later inherit their
  creator's mask), and the pin is verified afterwards from
  ``/proc/<pid>/task/*/status`` — the ``single_core`` fact is only reported
  after every thread shows the one-core mask (review re-check B2);
- ``RLIMIT_AS`` = virtual size after imports + ``memory_mib`` (the budget is
  for the model, interpreter/ORT overhead is measured and reported);
- ``RLIMIT_FSIZE = 0`` (``SIGXFSZ`` ignored, writes fail), optional
  ``RLIMIT_CPU``.

:func:`thread_states` reads the per-thread seccomp/affinity facts of any
process (``/proc/<pid>/task/*/status``) so callers and tests can audit the
worker's whole thread group, and :func:`apply_containment` only reports
``thread_group_synchronized`` after verifying it.

Windows: a Job object limits committed memory (private usage after imports
+ ``memory_mib``), active processes (1, so no child process) and affinity
(one core, job-wide). There is no unprivileged native no-egress primitive,
so ``strict`` fails closed; ``strict=False`` is an explicit *diagnostic*
mode whose results are never certified. Other POSIX systems: rlimits only,
``strict`` fails closed.
"""

from __future__ import annotations

import ctypes
import os
import struct
import sys
from dataclasses import asdict, dataclass
from typing import Any, Final

from .errors import WorkerError
from .limits import MIB


class IsolationUnavailable(WorkerError):
    """The requested isolation cannot be enforced on this platform (fail closed)."""


@dataclass(frozen=True, slots=True)
class IsolationPolicy:
    """What the worker must enforce before loading a model."""

    strict: bool = True
    memory_mib: int = 512
    cpu_seconds: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.memory_mib, int) or self.memory_mib <= 0:
            raise ValueError("memory_mib must be a positive integer")
        if self.cpu_seconds is not None and self.cpu_seconds <= 0:
            raise ValueError("cpu_seconds must be positive")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> IsolationPolicy:
        return cls(
            strict=bool(data["strict"]),
            memory_mib=int(data["memory_mib"]),
            cpu_seconds=None if data["cpu_seconds"] is None else int(data["cpu_seconds"]),
        )


# --- seccomp ---------------------------------------------------------------

_PR_SET_NO_NEW_PRIVS: Final[int] = 38
_SECCOMP_SET_MODE_FILTER: Final[int] = 1
_SECCOMP_FILTER_FLAG_TSYNC: Final[int] = 1
_RET_ALLOW: Final[int] = 0x7FFF0000
_RET_KILL_PROCESS: Final[int] = 0x80000000
_RET_EACCES: Final[int] = 0x00050000 | 13
_LD_W_ABS: Final[int] = 0x20
_JEQ_K: Final[int] = 0x15
_JGE_K: Final[int] = 0x35
_RET_K: Final[int] = 0x06
_AF_UNIX: Final[int] = 1

# arch id, x32 bit check, syscall numbers (socket, io_uring_setup, execve, execveat)
_ARCHES: Final[dict[str, tuple[int, bool, int, int, int, int]]] = {
    "x86_64": (0xC000003E, True, 41, 425, 59, 322),
    "aarch64": (0xC00000B7, False, 198, 425, 221, 281),
}

# __NR_seccomp for the seccomp(2) syscall (PR_SET_NO_NEW_PRIVS + TSYNC)
_SYS_SECCOMP: Final[dict[str, int]] = {"x86_64": 317, "aarch64": 277}


def seccomp_program(machine: str) -> list[tuple[int, int, int, int]]:
    """The BPF program (``(code, jt, jf, k)`` tuples) for `machine`."""
    if machine not in _ARCHES:
        raise IsolationUnavailable(f"no seccomp program for architecture {machine!r}")
    arch, x32, nr_socket, nr_uring, nr_execve, nr_execveat = _ARCHES[machine]
    prog: list[tuple[int, int, int, int]] = [
        (_LD_W_ABS, 0, 0, 4),  # seccomp_data.arch
        (_JEQ_K, 1, 0, arch),
        (_RET_K, 0, 0, _RET_KILL_PROCESS),
        (_LD_W_ABS, 0, 0, 0),  # seccomp_data.nr
    ]
    if x32:
        prog += [(_JGE_K, 0, 1, 0x40000000), (_RET_K, 0, 0, _RET_KILL_PROCESS)]
    for denied in (nr_uring, nr_execve, nr_execveat):
        prog += [(_JEQ_K, 0, 1, denied), (_RET_K, 0, 0, _RET_EACCES)]
    prog += [
        (_JEQ_K, 1, 0, nr_socket),
        (_RET_K, 0, 0, _RET_ALLOW),
        (_LD_W_ABS, 0, 0, 16),  # args[0] low 32 bits (little endian): domain
        (_JEQ_K, 0, 1, _AF_UNIX),
        (_RET_K, 0, 0, _RET_ALLOW),
        (_RET_K, 0, 0, _RET_EACCES),
    ]
    return prog


def _install_seccomp() -> None:
    """Install the BPF filter with ``SECCOMP_FILTER_FLAG_TSYNC``.

    The ``seccomp(2)`` syscall (not the per-thread prctl variant) installs
    the filter on **every thread of the worker thread group**, including the
    threads NumPy/ONNX/ORT already created at import time; threads created
    later inherit it. Any failure — including a kernel without TSYNC
    support — raises :class:`IsolationUnavailable` so strict containment
    fails closed.
    """
    if not sys.platform.startswith("linux"):  # pragma: no cover - narrows for type checkers
        raise IsolationUnavailable("seccomp is Linux-only")
    machine = os.uname().machine
    nr = _SYS_SECCOMP.get(machine)
    if nr is None:
        raise IsolationUnavailable(f"no seccomp syscall number for architecture {machine!r}")
    program = seccomp_program(machine)
    raw = b"".join(struct.pack("<HBBI", *insn) for insn in program)
    buffer = ctypes.create_string_buffer(raw, len(raw))

    class _Fprog(ctypes.Structure):
        _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.c_void_p)]

    fprog = _Fprog(len(program), ctypes.cast(buffer, ctypes.c_void_p))
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    if libc.prctl(_PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
        raise IsolationUnavailable(f"PR_SET_NO_NEW_PRIVS failed: errno {ctypes.get_errno()}")
    ret = libc.syscall(
        nr, _SECCOMP_SET_MODE_FILTER, _SECCOMP_FILTER_FLAG_TSYNC, ctypes.byref(fprog)
    )
    if ret != 0:
        raise IsolationUnavailable(
            f"seccomp filter not synchronized across the thread group: errno {ctypes.get_errno()}"
        )


def native_socket_denied() -> bool:
    """True when a native (C-level) AF_INET socket cannot be created."""
    import _socket

    try:
        sock = _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM)
    except OSError:
        return True
    sock.close()
    return False


# --- per-thread state (review re-check B2/B4) --------------------------------


def thread_states(pid: int = 0) -> dict[int, tuple[int, str]]:
    """Per-thread containment state from ``/proc`` (Linux only).

    Returns ``{tid: (seccomp filter count, Cpus_allowed_list)}`` for every
    thread of ``pid`` (0 = this process). Living threads whose status lacks
    the fields are a hard error; threads that exit while reading are
    skipped. Used by :func:`apply_containment` to verify the whole thread
    group and by parents/tests to audit a worker after initialization.
    """
    if not sys.platform.startswith("linux"):  # pragma: no cover - narrows for type checkers
        raise IsolationUnavailable("per-thread states are Linux-only")
    base = f"/proc/{pid}/task" if pid else "/proc/self/task"
    states: dict[int, tuple[int, str]] = {}
    for entry in os.listdir(base):
        try:
            with open(f"{base}/{entry}/status", encoding="ascii") as handle:
                text = handle.read()
        except OSError:
            continue  # the thread exited between listing and reading
        filters: int | None = None
        cpus: str | None = None
        for line in text.splitlines():
            if line.startswith("Seccomp_filters:"):
                filters = int(line.split(":", 1)[1].strip())
            elif line.startswith("Cpus_allowed_list:"):
                cpus = line.split(":", 1)[1].strip()
        if filters is None or cpus is None:
            raise IsolationUnavailable(
                f"thread {entry} status lacks Seccomp_filters/Cpus_allowed_list"
            )
        states[int(entry)] = (filters, cpus)
    return states


def thread_containment(pid: int = 0) -> dict[str, Any]:
    """Re-inspect the whole thread group: same filter stack, single core.

    ``ok`` is true only when every thread of the process shares one seccomp
    filter count (TSYNC keeps the stacks equal) and exactly one CPU.
    """
    try:
        states = thread_states(pid)
    except IsolationUnavailable:
        return {"ok": False, "threads": 0, "seccomp_filters": None, "cpus_allowed_list": None}
    counts = sorted({count for count, _cpus in states.values()})
    masks = sorted({cpus for _count, cpus in states.values()})
    single = len(masks) == 1 and "-" not in masks[0] and "," not in masks[0]
    return {
        "ok": bool(states) and len(counts) == 1 and single,
        "threads": len(states),
        "seccomp_filters": counts[0] if len(counts) == 1 else None,
        "cpus_allowed_list": masks[0] if len(masks) == 1 else None,
    }


def _pin_all_threads(core: int) -> None:
    """Pin every existing thread to ``core``; new threads inherit the creator's mask.

    Retries while threads come and go, then fails closed unless every thread
    shows the single-core mask.
    """
    if not sys.platform.startswith("linux"):  # pragma: no cover - narrows for type checkers
        raise IsolationUnavailable("thread pinning is Linux-only")
    for _attempt in range(3):
        for tid in list(thread_states()):
            try:
                os.sched_setaffinity(tid, {core})
            except ProcessLookupError:
                continue  # the thread exited; the next pass covers the rest
        masks = {_cpus for _tid, (_count, _cpus) in thread_states().items()}
        if masks == {str(core)}:
            return
    raise IsolationUnavailable(f"could not pin every thread to core {core}")


def _verify_thread_group(core: int) -> dict[int, tuple[int, str]]:
    """Fail closed unless every thread shares the filter stack and the one-core mask."""
    states = thread_states()
    if not states:
        raise IsolationUnavailable("no thread states could be read from /proc")
    counts = {count for count, _cpus in states.values()}
    if len(counts) != 1:
        raise IsolationUnavailable(
            f"seccomp filters are not synchronized across all threads: {sorted(states.values())}"
        )
    masks = {cpus for _count, cpus in states.values()}
    if masks != {str(core)}:
        raise IsolationUnavailable(f"not every thread is pinned to core {core}: {sorted(masks)}")
    return states


# --- platform containment ---------------------------------------------------


def _linux(policy: IsolationPolicy, facts: dict[str, Any]) -> None:
    if not sys.platform.startswith("linux"):  # pragma: no cover - narrows for type checkers
        return
    import resource
    import signal

    page = os.sysconf("SC_PAGE_SIZE")
    with open("/proc/self/statm", encoding="ascii") as handle:
        baseline = int(handle.read().split()[0]) * page
    cap = baseline + policy.memory_mib * MIB
    # Native boundary first, for the whole thread group, then pin and verify
    # every thread: import-time threads (NumPy/ORT) must not keep the old
    # policy, and later threads inherit their creator's (review re-check).
    _install_seccomp()
    core = sorted(os.sched_getaffinity(0))[0]
    _pin_all_threads(core)
    states = _verify_thread_group(core)
    facts["single_core"] = True
    facts["thread_group_synchronized"] = True
    facts["threads"] = len(states)
    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    facts["no_file_writes"] = True
    if policy.cpu_seconds is not None:
        resource.setrlimit(resource.RLIMIT_CPU, (policy.cpu_seconds, policy.cpu_seconds))
        facts["cpu_seconds"] = policy.cpu_seconds
    resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
    facts.update(memory_limit=True, baseline_bytes=baseline, memory_cap_bytes=cap)
    facts["no_exec"] = True
    facts["native_network_denied"] = native_socket_denied()


def _other_posix(policy: IsolationPolicy, facts: dict[str, Any]) -> None:
    if sys.platform == "win32":  # pragma: no cover - narrows for type checkers
        return
    import resource
    import signal

    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    facts["no_file_writes"] = True
    if policy.cpu_seconds is not None:
        resource.setrlimit(resource.RLIMIT_CPU, (policy.cpu_seconds, policy.cpu_seconds))
        facts["cpu_seconds"] = policy.cpu_seconds


def _windows(policy: IsolationPolicy, facts: dict[str, Any]) -> None:
    if sys.platform != "win32":  # pragma: no cover - narrows for type checkers
        return
    from ctypes import wintypes

    class _Basic(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _Io(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint64) for name in ("r", "w", "o", "rb", "wb", "ob")]

    class _Extended(ctypes.Structure):
        _fields_ = [
            ("Basic", _Basic),
            ("Io", _Io),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    class _Counters(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            *(
                (name, ctypes.c_size_t)
                for name in (
                    "PeakWorkingSetSize",
                    "WorkingSetSize",
                    "QuotaPeakPagedPoolUsage",
                    "QuotaPagedPoolUsage",
                    "QuotaPeakNonPagedPoolUsage",
                    "QuotaNonPagedPoolUsage",
                    "PagefileUsage",
                    "PeakPagefileUsage",
                    "PrivateUsage",
                )
            ),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.GetCurrentProcess.argtypes = []
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    kernel32.K32GetProcessMemoryInfo.restype = wintypes.BOOL
    kernel32.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    process = kernel32.GetCurrentProcess()
    counters = _Counters()
    counters.cb = ctypes.sizeof(_Counters)
    if not kernel32.K32GetProcessMemoryInfo(process, ctypes.byref(counters), counters.cb):
        raise IsolationUnavailable("GetProcessMemoryInfo failed")
    baseline = int(counters.PrivateUsage)
    cap = baseline + policy.memory_mib * MIB
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        raise IsolationUnavailable(f"CreateJobObject failed: {ctypes.get_last_error()}")
    info = _Extended()
    info.Basic.LimitFlags = 0x100 | 0x8 | 0x10 | 0x400  # memory, processes, affinity, die
    info.Basic.ActiveProcessLimit = 1
    info.Basic.Affinity = 1
    info.ProcessMemoryLimit = cap
    if not kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
        raise IsolationUnavailable(f"SetInformationJobObject failed: {ctypes.get_last_error()}")
    if not kernel32.AssignProcessToJobObject(job, process):
        raise IsolationUnavailable(f"AssignProcessToJobObject failed: {ctypes.get_last_error()}")
    facts.update(
        memory_limit=True,
        baseline_bytes=baseline,
        memory_cap_bytes=cap,
        single_core=True,
        no_child_processes=True,
    )
    facts["native_network_denied"] = native_socket_denied()


def apply_containment(policy: IsolationPolicy) -> dict[str, Any]:
    """Enforce what the platform allows; fail closed under ``policy.strict``."""
    facts: dict[str, Any] = {
        "platform": sys.platform,
        "strict": policy.strict,
        "memory_mib": policy.memory_mib,
        "memory_limit": False,
        "baseline_bytes": None,
        "memory_cap_bytes": None,
        "native_network_denied": False,
        "no_file_writes": False,
        "no_exec": False,
        "no_child_processes": False,
        "single_core": False,
        "thread_group_synchronized": False,
        "threads": 0,
        "cpu_seconds": None,
    }
    try:
        if sys.platform.startswith("linux"):
            _linux(policy, facts)
        elif sys.platform == "win32":
            _windows(policy, facts)
        else:
            _other_posix(policy, facts)
    except IsolationUnavailable:
        if policy.strict:
            raise
    except Exception as exc:  # any containment failure is fatal under strict
        if policy.strict:
            raise IsolationUnavailable(f"containment failed: {exc}") from exc
    if policy.strict:
        missing = [k for k in ("native_network_denied", "memory_limit") if not facts[k]]
        if missing:
            raise IsolationUnavailable(
                f"strict isolation unavailable on {sys.platform}: missing {missing}"
            )
    return facts
