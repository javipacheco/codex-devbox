"""Standalone sandbox supervisor/worker. Mounted read-only; never imports the API."""

import base64
import ctypes
import errno
import json
import os
import resource
import selectors
import stat
import subprocess
import sys
import time
import traceback

LIMIT = 16 * 1024
ARTIFACT_LIMIT = 10 * 1024 * 1024


def restrict():
    # Install after imports and before running untrusted code. Deny process creation,
    # program replacement and namespace/security APIs, including alternate syscall paths.
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(38, 1, 0, 0, 0) != 0:
        raise RuntimeError("no_new_privs unavailable")
    sec = ctypes.CDLL("libseccomp.so.2")
    sec.seccomp_init.argtypes = [ctypes.c_uint32]
    sec.seccomp_init.restype = ctypes.c_void_p
    sec.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    sec.seccomp_syscall_resolve_name.restype = ctypes.c_int
    sec.seccomp_rule_add.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint]
    sec.seccomp_load.argtypes = [ctypes.c_void_p]
    sec.seccomp_release.argtypes = [ctypes.c_void_p]
    ctx = sec.seccomp_init(0x7FFF0000)  # SCMP_ACT_ALLOW
    if not ctx:
        raise RuntimeError("seccomp unavailable")
    try:
        for name in (
            "clone",
            "clone3",
            "fork",
            "vfork",
            "execve",
            "execveat",
            "unshare",
            "setns",
            "mount",
            "umount2",
            "pivot_root",
            "chroot",
            "ptrace",
            "process_vm_readv",
            "process_vm_writev",
            "socket",
            "socketpair",
            "kill",
            "tkill",
            "tgkill",
            "pidfd_open",
            "pidfd_getfd",
            "pidfd_send_signal",
            "bpf",
            "perf_event_open",
            "userfaultfd",
            "io_uring_setup",
            "io_uring_enter",
            "io_uring_register",
            "open_by_handle_at",
            "name_to_handle_at",
            "keyctl",
            "add_key",
            "request_key",
            "prctl",
            "seccomp",
            "fsopen",
            "fsmount",
            "move_mount",
            "open_tree",
            "mount_setattr",
        ):
            number = sec.seccomp_syscall_resolve_name(name.encode())
            if number >= 0 and sec.seccomp_rule_add(ctx, 0x00050000 | errno.EPERM, number, 0) != 0:
                raise RuntimeError("seccomp rule unavailable")
        if sec.seccomp_load(ctx) != 0:
            raise RuntimeError("seccomp activation failed")
    finally:
        sec.seccomp_release(ctx)


def worker():
    resource.setrlimit(resource.RLIMIT_AS, (1024**3, 1024**3))
    resource.setrlimit(resource.RLIMIT_CPU, (15, 15))
    resource.setrlimit(resource.RLIMIT_FSIZE, (ARTIFACT_LIMIT, ARTIFACT_LIMIT))
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    # Initialize numerical libraries before denying clone/thread creation.
    import matplotlib
    import numpy
    import pandas

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    code = sys.stdin.read()
    try:
        restrict()
    except Exception:
        # Distinguish an unavailable security boundary from a user program error.
        sys.exit(125)
    namespace = {"__name__": "__main__", "np": numpy, "pd": pandas, "plt": plt}
    try:
        exec(compile(code, "<python_execution>", "exec"), namespace)
    except BaseException:
        traceback.print_exc()
        sys.exit(1)


def supervisor():
    request = json.load(sys.stdin)
    os.mkdir("/work/out")
    started = time.monotonic()
    child = subprocess.Popen(
        ["/runtime/bin/python", "-I", "/runner.py", "worker"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    child.stdin.write(request["code"].encode())
    child.stdin.close()
    outputs = {"stdout": bytearray(), "stderr": bytearray()}
    truncated = {"stdout": False, "stderr": False}
    selector = selectors.DefaultSelector()
    selector.register(child.stdout, selectors.EVENT_READ, "stdout")
    selector.register(child.stderr, selectors.EVENT_READ, "stderr")
    while selector.get_map():
        for key, _ in selector.select(0.1):
            data = os.read(key.fd, 8192)
            if not data:
                selector.unregister(key.fileobj)
                key.fileobj.close()
                continue
            name = key.data
            remaining = LIMIT - len(outputs[name])
            outputs[name].extend(data[:remaining])
            truncated[name] |= len(data) > remaining
    child.wait()
    result = {
        "status": "completed" if child.returncode == 0 else "failed",
        **{name: data.decode(errors="replace") for name, data in outputs.items()},
        "stdout_truncated": truncated["stdout"],
        "stderr_truncated": truncated["stderr"],
        "duration_ms": round((time.monotonic() - started) * 1000),
        "exit_code": child.returncode,
        "outputs": [],
    }
    if child.returncode == 125:
        result["infrastructure_error"] = True
    if child.returncode == 0:
        total = 0
        for entry in os.scandir("/work/out"):
            info = entry.stat(follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                result.update(
                    status="failed", stderr="Only regular output files are permitted", outputs=[]
                )
                break
            total += info.st_size
            if total > ARTIFACT_LIMIT or len(result["outputs"]) >= 32:
                result.update(status="failed", stderr="Artifact quota exceeded", outputs=[])
                break
            with open(entry.path, "rb") as stream:
                data = stream.read(ARTIFACT_LIMIT + 1)
            result["outputs"].append({"name": entry.name, "data": base64.b64encode(data).decode()})
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    if sys.argv[-1] == "worker":
        worker()
    else:
        supervisor()
