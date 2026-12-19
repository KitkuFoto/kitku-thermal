"""Enumerate Windows cameras with friendly names, without pygrabber."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from typing import Any

# Known USB IDs of T2S+ units (older and newer firmware / board revisions).
_T2S_IDS = {("04b4", "0100"), ("3474", "6002")}
_NAME_HINT = re.compile(r"T2S|InfiRay|Xinfrared|Infiray|IR\s*Camera|Thermal", re.I)
_VIDPID = re.compile(r"VID_([0-9A-Fa-f]{4})&PID_([0-9A-Fa-f]{4})")


def _preferred(name: str, vid: str, pid: str) -> bool:
    if (vid.lower(), pid.lower()) in _T2S_IDS:
        return True
    return bool(_NAME_HINT.search(name or ""))


def _parse_vid_pid(device_id: str) -> tuple[str, str]:
    match = _VIDPID.search(device_id or "")
    if not match:
        return "", ""
    return match.group(1).lower(), match.group(2).lower()


def list_dshow_devices() -> list[dict[str, Any]]:
    """Friendly names in DirectShow index order; empty if enumeration fails."""
    try:
        return _list_dshow_devices()
    except Exception:
        return []


def _list_dshow_devices() -> list[dict[str, Any]]:
    """Friendly names in DirectShow index order, via the system device enumerator."""
    if sys.platform != "win32":
        return []
    try:
        import ctypes
        from ctypes import POINTER, byref, c_int, c_ulong, c_void_p, c_wchar_p
        from ctypes import HRESULT, WINFUNCTYPE
        from ctypes.wintypes import DWORD
    except Exception:
        return []

    ole32 = ctypes.OleDLL("ole32")
    oleaut32 = ctypes.WinDLL("oleaut32")
    ole32.CoInitializeEx(None, 0)

    # GUIDs
    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", DWORD),
            ("Data2", ctypes.c_ushort),
            ("Data3", ctypes.c_ushort),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    def guid(text: str) -> GUID:
        # {xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx}
        t = text.strip("{}").split("-")
        data4 = bytes.fromhex(t[3] + t[4])
        return GUID(int(t[0], 16), int(t[1], 16), int(t[2], 16), (ctypes.c_ubyte * 8).from_buffer_copy(data4))

    CLSID_SystemDeviceEnum = guid("62BE5D10-60EB-11D0-BD3B-00A0C911CE86")
    CLSID_VideoInputDeviceCategory = guid("860BB310-5D01-11d0-BD3B-00A0C911CE86")
    IID_ICreateDevEnum = guid("29840822-5B84-11D0-BD3B-00A0C911CE86")
    IID_IEnumMoniker = guid("00000102-0000-0000-C000-000000000046")
    IID_IPropertyBag = guid("55272A00-42CB-11CE-8135-00AA004BB851")
    IID_IMoniker = guid("0000000F-0000-0000-C000-000000000046")

    # Minimal vtable calls through a void* IUnknown-style object.
    class IUnknown(ctypes.Structure):
        pass

    LP = POINTER(c_void_p)

    CoCreateInstance = ole32.CoCreateInstance
    CoCreateInstance.argtypes = [POINTER(GUID), c_void_p, DWORD, POINTER(GUID), POINTER(c_void_p)]
    CoCreateInstance.restype = HRESULT

    def vt(obj, index):
        vtbl = ctypes.cast(c_void_p(obj), POINTER(c_void_p))[0]
        return ctypes.cast(c_void_p(vtbl), POINTER(c_void_p))[index]

    devices: list[dict[str, Any]] = []
    enum_ptr = c_void_p()
    try:
        hr = CoCreateInstance(byref(CLSID_SystemDeviceEnum), None, 1, byref(IID_ICreateDevEnum), byref(enum_ptr))
    except OSError:
        return []
    if hr != 0 or not enum_ptr.value:
        return []
    try:
        # ICreateDevEnum::CreateClassEnumerator is slot 3 (after QI, AddRef, Release)
        CreateClassEnumerator = WINFUNCTYPE(HRESULT, c_void_p, POINTER(GUID), POINTER(c_void_p), DWORD)(vt(enum_ptr.value, 3))
        monikers = c_void_p()
        hr = CreateClassEnumerator(enum_ptr.value, byref(CLSID_VideoInputDeviceCategory), byref(monikers), 0)
        if hr != 0 or not monikers.value:
            return []
        # IEnumMoniker::Next slot 3
        Next = WINFUNCTYPE(HRESULT, c_void_p, DWORD, POINTER(c_void_p), POINTER(DWORD))(vt(monikers.value, 3))
        # IMoniker vtable: IUnknown 0-2, IPersist::GetClassID 3, IPersistStream 4-7
        # (IsDirty, Load, Save, GetSizeMax), BindToObject 8, BindToStorage 9.
        index = 0
        while True:
            moniker = c_void_p()
            fetched = DWORD(0)
            hr = Next(monikers.value, 1, byref(moniker), byref(fetched))
            if hr != 0 or fetched.value == 0 or not moniker.value:
                break
            name = f"Camera {index}"
            try:
                BindToStorage = WINFUNCTYPE(
                    HRESULT, c_void_p, c_void_p, c_void_p, POINTER(GUID), POINTER(c_void_p)
                )(vt(moniker.value, 9))
                bag = c_void_p()
                hr = BindToStorage(moniker.value, None, None, byref(IID_IPropertyBag), byref(bag))
                if hr == 0 and bag.value:
                    # IPropertyBag::Read is slot 3
                    # VARIANT for a BSTR
                    class VARIANT(ctypes.Structure):
                        _fields_ = [
                            ("vt", ctypes.c_ushort),
                            ("wReserved1", ctypes.c_ushort),
                            ("wReserved2", ctypes.c_ushort),
                            ("wReserved3", ctypes.c_ushort),
                            ("bstrVal", c_void_p),
                            ("_pad", c_void_p),
                        ]

                    Read = WINFUNCTYPE(HRESULT, c_void_p, c_wchar_p, POINTER(VARIANT), c_void_p)(vt(bag.value, 3))
                    var = VARIANT()
                    hr = Read(bag.value, "FriendlyName", byref(var), None)
                    if hr == 0 and var.bstrVal:
                        SysStringLen = oleaut32.SysStringLen
                        SysStringLen.argtypes = [c_void_p]
                        SysStringLen.restype = DWORD
                        nchars = int(SysStringLen(var.bstrVal))
                        name = ctypes.wstring_at(var.bstrVal, nchars)
                        oleaut32.SysFreeString(var.bstrVal)
                    # Release bag: IUnknown::Release slot 2
                    WINFUNCTYPE(c_ulong, c_void_p)(vt(bag.value, 2))(bag.value)
            except Exception:
                pass
            finally:
                WINFUNCTYPE(c_ulong, c_void_p)(vt(moniker.value, 2))(moniker.value)
            devices.append({"index": index, "name": name, "backend": "MSMF"})
            index += 1
        WINFUNCTYPE(c_ulong, c_void_p)(vt(monikers.value, 2))(monikers.value)
    finally:
        WINFUNCTYPE(c_ulong, c_void_p)(vt(enum_ptr.value, 2))(enum_ptr.value)
    return devices


def list_wmi_cameras() -> list[dict[str, Any]]:
    """Camera / image PnP devices with names and USB VID:PID, via PowerShell."""
    if sys.platform != "win32":
        return []
    command = (
        "Get-CimInstance Win32_PnPEntity | "
        "Where-Object { $_.PNPClass -in @('Camera','Image') "
        "-or $_.Name -match 'T2S|InfiRay|Xinfrared|Infiray|IR\\s*Camera|Thermal' } | "
        "Select-Object Name, PNPDeviceID | ConvertTo-Json -Compress"
    )
    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
    except Exception:
        return []
    text = (completed.stdout or "").strip()
    if not text:
        return []
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    if isinstance(data, dict):
        data = [data]
    results = []
    for item in data:
        name = str(item.get("Name") or "")
        pnp = str(item.get("PNPDeviceID") or "")
        vid, pid = _parse_vid_pid(pnp)
        results.append({"name": name, "pnp_id": pnp, "vid": vid, "pid": pid})
    return results


def list_windows_cameras() -> list[dict[str, Any]]:
    """Devices for list_devices(): id camera:N, friendly name, MSMF backend, VID/PID if known."""
    dshow = list_dshow_devices()
    wmi = list_wmi_cameras()
    # Attach VID/PID from WMI by case-insensitive name.
    wmi_by_name = {item["name"].lower(): item for item in wmi if item.get("name")}
    devices: list[dict[str, Any]] = []
    used_names = set()
    for item in dshow:
        info = dict(item)
        extra = wmi_by_name.get(str(item.get("name") or "").lower(), {})
        vid = extra.get("vid", "")
        pid = extra.get("pid", "")
        name = str(item.get("name") or f"Camera {item['index']}")
        preferred = _preferred(name, vid, pid)
        ident = f"camera:{item['index']}"
        devices.append(
            {
                "id": ident,
                "name": name,
                "kind": "camera",
                "index": int(item["index"]),
                "backend": "MSMF",
                "vid": vid,
                "pid": pid,
                "preferred": preferred,
            }
        )
        used_names.add(name.lower())
    # WMI-only entries (no DShow index): append after, still given an index guess.
    next_index = len(devices)
    for extra in wmi:
        name = extra.get("name") or ""
        if name.lower() in used_names:
            continue
        preferred = _preferred(name, extra.get("vid", ""), extra.get("pid", ""))
        devices.append(
            {
                "id": f"camera:{next_index}",
                "name": name,
                "kind": "camera",
                "index": next_index,
                "backend": "MSMF",
                "vid": extra.get("vid", ""),
                "pid": extra.get("pid", ""),
                "preferred": preferred,
            }
        )
        next_index += 1
        used_names.add(name.lower())
    # Prefer T2S+ first in the list but keep ids stable (index is capture index).
    devices.sort(key=lambda item: (not item.get("preferred"), item.get("index", 0)))
    if not devices:
        devices.append(
            {
                "id": "camera:0",
                "name": "MSMF camera 0",
                "kind": "camera",
                "index": 0,
                "backend": "MSMF",
                "vid": "",
                "pid": "",
                "preferred": False,
            }
        )
    return devices
