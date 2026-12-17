"""Publish BDS inventory contents with native stack IDs after a shared restore."""
import ctypes
import hashlib
from importlib.metadata import version
from pathlib import Path
import platform
import sys


# Exact official BDS identities; the bridge must also identify the matching SDK.
PROFILES = {
    "linux": ("inventory_sync.so", "e8acca93e468e523677c2958c9c93c1aab8e26e85c38a7cced9aa1c85514c765"),
    "win32": ("inventory_sync.dll", "b291c6ad67f821e3fedef46a0b6f11a18c9168de7b4f321c7db8d69ad3680cd0"),
}
_library = None


def _executable():
    if sys.platform == "linux":
        return Path("/proc/self/exe")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    get_name = kernel.GetModuleFileNameW
    get_name.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint]
    get_name.restype = ctypes.c_uint
    buffer = ctypes.create_unicode_buffer(32768)
    size = get_name(None, buffer, len(buffer))
    if not size or size == len(buffer):
        raise RuntimeError("Cannot identify the running Bedrock executable")
    return Path(buffer.value)


def ensure_native():
    global _library
    if _library is not None:
        return _library
    if sys.platform not in PROFILES or platform.machine().lower() not in {"amd64", "x86_64"}:
        raise RuntimeError("Inventory Share requires Windows/Linux x86-64 BDS 1.26.71.1")
    if version("endstone") != "0.11.18":
        raise RuntimeError("Inventory refresh requires Endstone 0.11.18 with BDS 1.26.71.1")
    filename, expected = PROFILES[sys.platform]
    digest = hashlib.sha256()
    with _executable().open("rb") as executable:
        for chunk in iter(lambda: executable.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != expected:
        raise RuntimeError("Unsupported Bedrock binary for native inventory refresh; use BDS 1.26.71.1")
    # PyDLL retains the GIL, propagates CPython errors, and allows native send
    # callbacks to enter Endstone's Python packet listeners on the server thread.
    library = ctypes.PyDLL(str(Path(__file__).parent / "_native" / filename))
    library.invshare_endstone_version.argtypes = []
    library.invshare_endstone_version.restype = ctypes.c_char_p
    if library.invshare_endstone_version() != b"0.11.18":
        raise RuntimeError("Native inventory bridge was built for a different Endstone SDK; rebuild native/")
    library.invshare_refresh.argtypes = [ctypes.py_object]
    library.invshare_refresh.restype = ctypes.c_int
    _library = library
    return library


def refresh_inventory(inventory):
    if ensure_native().invshare_refresh(inventory) != 1:
        raise RuntimeError("Native inventory refresh failed")
