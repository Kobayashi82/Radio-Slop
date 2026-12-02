"""Procesos hijos que no sobreviven a este: en Windows, dentro de un «job» que los cierra aunque nos maten a lo bruto."""
import os
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import httpx

_job = None


def _atar(p: subprocess.Popen):
    global _job
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes as w

    class Basica(ctypes.Structure):
        _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("flags", w.DWORD), ("c", ctypes.c_size_t),
                    ("d", ctypes.c_size_t), ("e", w.DWORD), ("f", ctypes.c_size_t), ("g", w.DWORD), ("h", w.DWORD)]

    class Extendida(ctypes.Structure):
        _fields_ = [("basica", Basica), ("io", ctypes.c_uint64 * 6), ("m", ctypes.c_size_t * 4)]

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = w.HANDLE
    k.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]
    k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    if _job is None:
        _job = k.CreateJobObjectW(None, None)
        x = Extendida()
        x.basica.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        k.SetInformationJobObject(_job, 9, ctypes.byref(x), ctypes.sizeof(x))
    k.AssignProcessToJobObject(_job, int(p._handle))


def lanzar(cmd: list, cwd: Path, registro: Path, env: dict | None = None) -> subprocess.Popen:
    registro.parent.mkdir(parents=True, exist_ok=True)
    with open(registro, "w", encoding="utf-8") as f:
        p = subprocess.Popen([str(c) for c in cmd], cwd=cwd, stdout=f, stderr=subprocess.STDOUT,
                             env={**os.environ, "PYTHONIOENCODING": "utf-8", **(env or {})},
                             creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
    _atar(p)
    return p


def matar(p: subprocess.Popen):
    if p.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
    else:
        p.kill()
    p.wait(timeout=30)


def ejecutar(cmd: list, cwd: Path, registro: Path, limite: float, parar, env: dict | None = None,
             vigilar=lambda: None) -> int:
    """Ejecuta un trabajo hasta que acabe, se pase del límite o se pida parar. Devuelve su código."""
    p = lanzar(cmd, cwd, registro, env)
    fin = time.monotonic() + limite
    try:
        while p.poll() is None:
            if parar.wait(0.5):
                raise InterruptedError
            vigilar()
            if time.monotonic() > fin:
                raise TimeoutError(f"{Path(str(cmd[0])).name}: más de {limite:.0f} s")
        return p.returncode
    finally:
        matar(p)


@contextmanager
def servidor(cmd: list, cwd: Path, registro: Path, salud: str, parar, limite: float = 180):
    p = lanzar(cmd, cwd, registro)
    try:
        fin = time.monotonic() + limite
        while True:
            if p.poll() is not None:
                raise RuntimeError(f"El servidor se ha cerrado; mira {registro}")
            try:
                if httpx.get(salud, timeout=2).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            if time.monotonic() > fin:
                raise TimeoutError(f"El servidor no responde; mira {registro}")
            if parar.wait(0.5):
                raise InterruptedError
        yield
    finally:
        matar(p)
