"""Small macOS helpers through the Objective-C runtime (ctypes, no extra packages)."""
from __future__ import annotations

import ctypes
import ctypes.util

_objc = None


def _rt():
    global _objc
    if _objc is None:
        _objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
        ctypes.cdll.LoadLibrary("/System/Library/Frameworks/Foundation.framework/Foundation")
        _objc.objc_getClass.restype = ctypes.c_void_p
        _objc.objc_getClass.argtypes = [ctypes.c_char_p]
        _objc.sel_registerName.restype = ctypes.c_void_p
        _objc.sel_registerName.argtypes = [ctypes.c_char_p]
        _objc.objc_autoreleasePoolPush.restype = ctypes.c_void_p
        _objc.objc_autoreleasePoolPop.argtypes = [ctypes.c_void_p]
    return _objc


def _send(restype, obj, sel: str, *args: tuple):
    """objc_msgSend with an exact prototype per call (required on Apple silicon)."""
    rt = _rt()
    f = ctypes.CFUNCTYPE(restype, ctypes.c_void_p, ctypes.c_void_p, *[a[0] for a in args])(
        ctypes.cast(rt.objc_msgSend, ctypes.c_void_p).value)
    return f(obj, rt.sel_registerName(sel.encode()), *[a[1] for a in args])


def _nsstring(s: str):
    return _send(ctypes.c_void_p, _rt().objc_getClass(b"NSString"), "stringWithUTF8String:", (ctypes.c_char_p, s.encode("utf-8")))


def _pystr(ns) -> str | None:
    if not ns:
        return None
    b = _send(ctypes.c_char_p, ns, "UTF8String")
    return b.decode("utf-8") if b else None


def move_to_trash(path: str) -> str:
    """NSFileManager trashItemAtURL: the file goes to the Trash of its volume, no permission prompt.
    Returns where it now is (inside the Trash). Raises OSError when macOS refuses."""
    rt = _rt()
    pool = rt.objc_autoreleasePoolPush()
    try:
        url = _send(ctypes.c_void_p, rt.objc_getClass(b"NSURL"), "fileURLWithPath:", (ctypes.c_void_p, _nsstring(path)))
        fm = _send(ctypes.c_void_p, rt.objc_getClass(b"NSFileManager"), "defaultManager")
        out = ctypes.c_void_p()
        err = ctypes.c_void_p()
        ok = _send(ctypes.c_bool, fm, "trashItemAtURL:resultingItemURL:error:", (ctypes.c_void_p, url),
                   (ctypes.c_void_p, ctypes.addressof(out)), (ctypes.c_void_p, ctypes.addressof(err)))
        if not ok:
            msg = _pystr(_send(ctypes.c_void_p, err.value, "localizedDescription")) if err.value else None
            raise OSError(msg or "macOS did not move the file to the Trash")
        return _pystr(_send(ctypes.c_void_p, out.value, "path")) or ""
    finally:
        rt.objc_autoreleasePoolPop(pool)
