"""Opt-in checks for the dedicated Windows Broker lab. No key or token input."""

import ctypes
import os
import re
import sys
from ctypes import wintypes as win
from pathlib import Path

import pytest

# Each right is requested separately. Denial of a combined request would not
# establish which individual rights the current process actually has.
READ_DATA = 0x1
WRITE_DATA = 0x2
APPEND_DATA = 0x4
DELETE_CHILD = 0x40
DELETE = 0x10000
WRITE_DAC = 0x40000
WRITE_OWNER = 0x80000
QUERY_STATUS = 0x4
CHANGE_CONFIG = 0x2
START = 0x10
STOP = 0x20
ACCESS_DENIED = 5
OPEN_EXISTING = 3
SHARE_ALL = 7
BACKUP_SEMANTICS = 0x02000000  # Required to open an existing directory.

DIRECTORIES = (".", "Private", "Runtime", "Report")
PRIVATE = ("Private", "Private/transport.dpapi")
RUNTIME = ("Runtime", "Runtime/host.py", "Runtime/FixedBroker.exe", "Runtime/python.exe")
READABLE = (".", "Report", "Report/recipient.pem", "Report/status.json")


def _file_checks():
    for path in READABLE:
        yield path, READ_DATA, 0
    for path in PRIVATE + RUNTIME:
        yield path, READ_DATA, ACCESS_DENIED
    for path in PRIVATE + RUNTIME + READABLE:
        for right in (WRITE_DATA, APPEND_DATA, DELETE, WRITE_DAC, WRITE_OWNER):
            yield path, right, ACCESS_DENIED
    for path in DIRECTORIES:
        yield path, DELETE_CHILD, ACCESS_DENIED


def _service_checks():
    yield QUERY_STATUS, 0
    for right in (CHANGE_CONFIG, START, STOP, DELETE, WRITE_DAC, WRITE_OWNER):
        yield right, ACCESS_DENIED


def test_boundary_matrix():
    files = list(_file_checks())
    service = list(_service_checks())
    assert len({(path, right) for path, right, _ in files}) == len(files) == 64
    assert len({right for right, _ in service}) == len(service) == 7
    assert sum(code == ACCESS_DENIED for _, _, code in files) == 60
    assert sum(code == ACCESS_DENIED for _, code in service) == 6


def _bind(library, name, result, *args):
    function = getattr(library, name)
    function.restype = result
    function.argtypes = args
    return function


def _result(handle, close):
    if handle in (None, ctypes.c_void_p(-1).value):
        code = ctypes.get_last_error()
        if not code:
            pytest.fail("Handle acquisition failed without a Windows error")
        return code
    if not close(handle):
        pytest.fail("Failed to close the test handle")
    return 0


@pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows service control")
def test_windows_broker_worker_access():
    name = os.environ.get("MADK_TEST_BROKER_SERVICE")
    if name is None:
        pytest.skip("Requires the isolated Windows Broker lab")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,63}", name):
        pytest.fail("Expected a lab service name without a path")

    root = Path(os.environ["ProgramFiles"]) / name
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    open_file = _bind(
        kernel, "CreateFileW", win.HANDLE, win.LPCWSTR, win.DWORD, win.DWORD,
        win.LPVOID, win.DWORD, win.DWORD, win.HANDLE,
    )
    close_file = _bind(kernel, "CloseHandle", win.BOOL, win.HANDLE)
    connect = _bind(
        advapi, "OpenSCManagerW", win.HANDLE, win.LPCWSTR, win.LPCWSTR, win.DWORD,
    )
    open_service = _bind(
        advapi, "OpenServiceW", win.HANDLE, win.HANDLE, win.LPCWSTR, win.DWORD,
    )
    close_service = _bind(advapi, "CloseServiceHandle", win.BOOL, win.HANDLE)

    for path, right, expected in _file_checks():
        handle = open_file(
            str(root / path), right, SHARE_ALL, None, OPEN_EXISTING, BACKUP_SEMANTICS, None,
        )
        actual = _result(handle, close_file)
        assert actual == expected, (path, right, actual)

    manager = connect(None, None, 1)  # SC_MANAGER_CONNECT
    if not manager:
        pytest.fail("Cannot connect to the local service manager")
    try:
        for right, expected in _service_checks():
            actual = _result(open_service(manager, name, right), close_service)
            assert actual == expected, (right, actual)
    finally:
        if not close_service(manager):
            pytest.fail("Failed to close the service manager handle")
