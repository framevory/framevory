import asyncio
import contextlib
import ctypes
import ctypes.util
import errno
import os
import resource
import signal
from collections.abc import Sequence
from dataclasses import dataclass

from framevory.common.errors import DomainError

SCMP_ACT_ALLOW = 0x7FFF0000
SCMP_ACT_ERRNO = 0x00050000
DENIED_SYSCALLS = (
    "socket",
    "socketpair",
    "execve",
    "execveat",
    "ptrace",
    "process_vm_readv",
    "process_vm_writev",
    "pidfd_getfd",
    "open",
    "openat",
    "openat2",
    "creat",
    "open_by_handle_at",
    "link",
    "linkat",
    "symlink",
    "symlinkat",
    "rename",
    "renameat",
    "renameat2",
    "unlink",
    "unlinkat",
    "mknod",
    "mknodat",
    "io_uring_setup",
    "io_uring_enter",
    "io_uring_register",
)
CHILD_ENV = {
    "PATH": "/usr/bin:/bin",
    "LANG": "C.UTF-8",
    "OMP_NUM_THREADS": "1",
    "OPENBLAS_NUM_THREADS": "1",
    "MKL_NUM_THREADS": "1",
    "MALLOC_ARENA_MAX": "2",
}
LIMIT_SIGNALS = (-signal.SIGXCPU, -signal.SIGKILL, -signal.SIGSEGV, -signal.SIGXFSZ)


class SandboxError(DomainError):
    """The confined process could not run, or it stopped at a limit."""

    code = "decoder_failed"


@dataclass(frozen=True)
class Limits:
    """Resources that one confined process may use."""

    memory_bytes: int
    cpu_seconds: int
    file_bytes: int = 64 * 1024**2
    open_files: int = 64


def _deny_syscalls(names: Sequence[str]) -> None:
    """Load a seccomp filter that makes the named system calls fail with EPERM."""
    path = ctypes.util.find_library("seccomp") or "libseccomp.so.2"
    try:
        lib = ctypes.CDLL(path)
    except OSError as exc:
        raise SandboxError("libseccomp is not available", code="sandbox_unavailable") from exc
    lib.seccomp_init.restype = ctypes.c_void_p
    lib.seccomp_init.argtypes = [ctypes.c_uint32]
    lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    lib.seccomp_rule_add.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint]
    lib.seccomp_load.argtypes = [ctypes.c_void_p]
    lib.seccomp_release.argtypes = [ctypes.c_void_p]
    context = lib.seccomp_init(SCMP_ACT_ALLOW)
    if not context:
        raise SandboxError("The system call filter cannot start", code="sandbox_unavailable")
    try:
        for name in names:
            number = lib.seccomp_syscall_resolve_name(name.encode())
            if number < 0:
                continue
            if lib.seccomp_rule_add(context, SCMP_ACT_ERRNO | errno.EPERM, number, 0) != 0:
                raise SandboxError(f"Cannot filter {name}", code="sandbox_unavailable")
        if lib.seccomp_load(context) != 0:
            raise SandboxError("The system call filter cannot load", code="sandbox_unavailable")
    finally:
        lib.seccomp_release(context)


def confine(limits: Limits) -> None:
    """Limit resources and deny sockets, programs and file opens; open files first."""
    resource.setrlimit(resource.RLIMIT_AS, (limits.memory_bytes, limits.memory_bytes))
    resource.setrlimit(resource.RLIMIT_CPU, (limits.cpu_seconds, limits.cpu_seconds + 5))
    resource.setrlimit(resource.RLIMIT_FSIZE, (limits.file_bytes, limits.file_bytes))
    resource.setrlimit(resource.RLIMIT_NOFILE, (limits.open_files, limits.open_files))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    _deny_syscalls(DENIED_SYSCALLS)


async def _kill(process: asyncio.subprocess.Process) -> None:
    """Stop a child and everything it started, then reap it."""
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    await asyncio.shield(process.wait())


async def run_confined(argv: Sequence[str], payload: bytes, timeout_seconds: float) -> bytes:
    """Run a program with a clean environment and wall-clock limit; return its output."""
    process = await asyncio.create_subprocess_exec(
        *argv,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env=CHILD_ENV,
        start_new_session=True,
    )
    try:
        output, _ = await asyncio.wait_for(process.communicate(payload), timeout_seconds)
    except TimeoutError:
        await _kill(process)
        raise SandboxError("The decoder took too long", code="decoder_timeout") from None
    except asyncio.CancelledError:
        await _kill(process)
        raise
    if process.returncode in LIMIT_SIGNALS:
        raise SandboxError("The decoder reached a resource limit", code="decoder_limit")
    if process.returncode != 0:
        raise SandboxError(f"The decoder stopped with status {process.returncode}")
    return output
