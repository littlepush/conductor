"""Read one generic-password item from the macOS Keychain.

zcode 4.x keeps the credential encryption key in the login keychain as a
generic-password item (service ``ZCode Credential Encryption``, account = the
sha256 hex of the credentials file path). Baton reads the item in-process
through the Security framework so the system authorization prompt names the
baton process instead of a shared command-line tool. The first read triggers
a system prompt; choosing "Always Allow" trusts the calling binary for later
reads.

Only macOS is supported. Other platforms raise :class:`KeychainUnsupportedError`.

Example:
    secret = read_generic_password("ZCode Credential Encryption", account)
"""

from __future__ import annotations

import ctypes
import sys

_ERR_SEC_SUCCESS = 0
_ERR_SEC_ITEM_NOT_FOUND = -25300
_ERR_SEC_USER_CANCELED = -128
_ERR_SEC_AUTH_FAILED = -25293
_ERR_SEC_INTERACTION_NOT_ALLOWED = -25308

_K_CF_STRING_ENCODING_UTF8 = 0x08000100

_CORE_FOUNDATION_PATH = "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
_SECURITY_PATH = "/System/Library/Frameworks/Security.framework/Security"


class KeychainError(Exception):
    """A keychain read failed; the message names the reason and the action."""


class KeychainItemNotFound(KeychainError):
    """The requested keychain item does not exist."""


class KeychainAccessDenied(KeychainError):
    """The user or the system refused access to the keychain item."""


class KeychainUnsupportedError(KeychainError):
    """Keychain reads are not implemented on this platform."""


class _CFDictionaryKeyCallBacks(ctypes.Structure):
    """Mirror of the CoreFoundation CFDictionaryKeyCallBacks struct."""

    _fields_ = [
        ("version", ctypes.c_long),
        ("retain", ctypes.c_void_p),
        ("release", ctypes.c_void_p),
        ("copy_description", ctypes.c_void_p),
        ("equal", ctypes.c_void_p),
        ("hash", ctypes.c_void_p),
    ]


class _CFDictionaryValueCallBacks(ctypes.Structure):
    """Mirror of the CoreFoundation CFDictionaryValueCallBacks struct."""

    _fields_ = [
        ("version", ctypes.c_long),
        ("retain", ctypes.c_void_p),
        ("release", ctypes.c_void_p),
        ("copy_description", ctypes.c_void_p),
        ("equal", ctypes.c_void_p),
    ]


class _Frameworks:
    """Lazily loaded CoreFoundation and Security framework bindings."""

    def __init__(self) -> None:
        self._cf = ctypes.CDLL(_CORE_FOUNDATION_PATH)
        self._sec = ctypes.CDLL(_SECURITY_PATH)
        cf = self._cf
        cf.CFStringCreateWithCString.restype = ctypes.c_void_p
        cf.CFStringCreateWithCString.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_uint32,
        ]
        cf.CFDictionaryCreate.restype = ctypes.c_void_p
        cf.CFDictionaryCreate.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.c_long,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        cf.CFDataGetLength.restype = ctypes.c_long
        cf.CFDataGetLength.argtypes = [ctypes.c_void_p]
        cf.CFDataGetBytePtr.restype = ctypes.POINTER(ctypes.c_ubyte)
        cf.CFDataGetBytePtr.argtypes = [ctypes.c_void_p]
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        self._sec.SecItemCopyMatching.restype = ctypes.c_int32
        self._sec.SecItemCopyMatching.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
        ]

    def security_constant(self, name: str) -> int:
        """Return the pointer value of an exported Security framework constant."""
        return ctypes.c_void_p.in_dll(self._sec, name).value or 0

    def core_foundation_constant(self, name: str) -> int:
        """Return the pointer value of an exported CoreFoundation constant."""
        return ctypes.c_void_p.in_dll(self._cf, name).value or 0

    def cf_string(self, value: str) -> int:
        """Create a CoreFoundation string and return its pointer."""
        ref = self._cf.CFStringCreateWithCString(
            None, value.encode("utf-8"), _K_CF_STRING_ENCODING_UTF8
        )
        if not ref:
            raise KeychainError("cannot allocate a CoreFoundation string")
        return ref

    def copy_matching_password(self, service: str, account: str) -> str:
        """Return the password data of one generic-password item."""
        key_callbacks = _CFDictionaryKeyCallBacks.in_dll(self._cf, "kCFTypeDictionaryKeyCallBacks")
        value_callbacks = _CFDictionaryValueCallBacks.in_dll(
            self._cf, "kCFTypeDictionaryValueCallBacks"
        )
        service_ref = self.cf_string(service)
        account_ref = self.cf_string(account)
        try:
            keys = (ctypes.c_void_p * 4)(
                self.security_constant("kSecClass"),
                self.security_constant("kSecAttrService"),
                self.security_constant("kSecAttrAccount"),
                self.security_constant("kSecReturnData"),
            )
            values = (ctypes.c_void_p * 4)(
                self.security_constant("kSecClassGenericPassword"),
                service_ref,
                account_ref,
                self.core_foundation_constant("kCFBooleanTrue"),
            )
            query = self._cf.CFDictionaryCreate(
                None,
                keys,
                values,
                4,
                ctypes.byref(key_callbacks),
                ctypes.byref(value_callbacks),
            )
            if not query:
                raise KeychainError("cannot allocate the keychain query dictionary")
            try:
                result = ctypes.c_void_p()
                status = self._sec.SecItemCopyMatching(query, ctypes.byref(result))
            finally:
                self._cf.CFRelease(query)
        finally:
            self._cf.CFRelease(service_ref)
            self._cf.CFRelease(account_ref)
        if status != _ERR_SEC_SUCCESS:
            raise _status_error(status)
        try:
            length = self._cf.CFDataGetLength(result)
            buffer = self._cf.CFDataGetBytePtr(result)
            data = bytes(bytearray(buffer[:length])) if length and buffer else b""
        finally:
            self._cf.CFRelease(result)
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise KeychainError("the keychain item is not valid UTF-8 text") from exc


_FRAMEWORKS: _Frameworks | None = None


def _frameworks() -> _Frameworks:
    """Return the shared framework bindings, loading them on first use."""
    global _FRAMEWORKS
    if _FRAMEWORKS is None:
        _FRAMEWORKS = _Frameworks()
    return _FRAMEWORKS


def _status_error(status: int) -> KeychainError:
    """Map an OSStatus from SecItemCopyMatching to a keychain error."""
    if status == _ERR_SEC_ITEM_NOT_FOUND:
        return KeychainItemNotFound(
            "the zcode credential key is not in the macOS Keychain; "
            "open ZCode once and make sure the account is logged in"
        )
    if status in (_ERR_SEC_USER_CANCELED, _ERR_SEC_AUTH_FAILED, _ERR_SEC_INTERACTION_NOT_ALLOWED):
        return KeychainAccessDenied(
            "macOS refused keychain access to the zcode credential key; "
            'choose "Always Allow" when the system asks for access, or grant '
            "the baton binary access in Keychain Access"
        )
    return KeychainError(
        f"reading the zcode credential key from the macOS Keychain failed (OSStatus {status})"
    )


def read_generic_password(service: str, account: str) -> str:
    """Return the UTF-8 password data of one generic-password keychain item.

    Raises KeychainItemNotFound when the item is absent, KeychainAccessDenied
    when access is refused, KeychainUnsupportedError on non-macOS platforms,
    and KeychainError for every other failure.

    Example:
        read_generic_password("ZCode Credential Encryption", "<sha256 hex>")
    """
    if sys.platform != "darwin":
        raise KeychainUnsupportedError(
            "reading the zcode 4.x credential key from the system credential "
            "store is not supported on this platform yet; set "
            "ZCODE_CREDENTIAL_SECRET or ZCODE_CREDENTIAL_SECRET_FILE to use a "
            "managed credential key instead"
        )
    return _frameworks().copy_matching_password(service, account)
