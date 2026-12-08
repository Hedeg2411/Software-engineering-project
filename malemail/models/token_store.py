"""Local File & Token Store (FR-03, NFR-06).

Refresh tokens are encrypted with the Windows Data Protection API (DPAPI),
which ties the ciphertext to the logged-in Windows user. The application
never stores its own key. One file per account, named by a hash of the
address so the file name does not reveal it either.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import sys
from ctypes import wintypes
from pathlib import Path
from typing import Optional, Protocol


class Protector(Protocol):
    def protect(self, data: bytes) -> bytes: ...
    def unprotect(self, data: bytes) -> bytes: ...


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


class DpapiProtector:
    """CryptProtectData / CryptUnprotectData via ctypes (no extra package)."""

    _ENTROPY = b"MaleMail-token-store-v1"

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise OSError("DPAPI token encryption is only available on Windows (NFR-09)")
        self._crypt32 = ctypes.windll.crypt32
        self._kernel32 = ctypes.windll.kernel32

    @staticmethod
    def _blob(data: bytes) -> tuple[_DataBlob, ctypes.Array]:
        buffer = ctypes.create_string_buffer(data, len(data))
        return _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer

    def _call(self, func, data: bytes) -> bytes:
        blob_in, _keep_in = self._blob(data)
        entropy, _keep_entropy = self._blob(self._ENTROPY)
        blob_out = _DataBlob()
        ok = func(ctypes.byref(blob_in), None, ctypes.byref(entropy), None, None, 0x1, ctypes.byref(blob_out))
        if not ok:
            raise ctypes.WinError()
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            self._kernel32.LocalFree(blob_out.pbData)

    def protect(self, data: bytes) -> bytes:
        return self._call(self._crypt32.CryptProtectData, data)

    def unprotect(self, data: bytes) -> bytes:
        return self._call(self._crypt32.CryptUnprotectData, data)


class TokenStore:
    """Encrypted per-account token files."""

    def __init__(self, folder: Path | str, protector: Optional[Protector] = None):
        self._folder = Path(folder)
        self._folder.mkdir(parents=True, exist_ok=True)
        self._protector = protector or DpapiProtector()

    def path_for(self, email: str) -> Path:
        digest = hashlib.sha256(email.strip().lower().encode("utf-8")).hexdigest()[:32]
        return self._folder / f"{digest}.token"

    def save(self, email: str, provider: str, token_data: str) -> None:
        payload = json.dumps({"email": email, "provider": provider, "token": token_data}).encode("utf-8")
        path = self.path_for(email)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(self._protector.protect(payload))
        tmp.replace(path)

    def load(self, email: str) -> Optional[dict]:
        path = self.path_for(email)
        if not path.exists():
            return None
        return self._decode(path)

    def _decode(self, path: Path) -> Optional[dict]:
        try:
            return json.loads(self._protector.unprotect(path.read_bytes()).decode("utf-8"))
        except (OSError, ValueError):
            return None

    def delete(self, email: str) -> None:
        path = self.path_for(email)
        if path.exists():
            path.unlink()

    def all(self) -> list[dict]:
        result = []
        for path in sorted(self._folder.glob("*.token")):
            data = self._decode(path)
            if data:
                result.append(data)
        return result
