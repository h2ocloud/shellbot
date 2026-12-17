"""voice_hotkey — the voice hotkeys (Ctrl+Option+V, voice control; Ctrl+Option+M, voice mode), registered through Carbon.

Leaf module, macOS only, standard library plus ctypes. main.py owns the first hotkey (Ctrl+Option+Space, id 1); this is a
separate registration with its own id, so switching one on or off never touches the other. Carbon hands every hotkey press to
every handler installed on the application target, so both handlers read which hotkey was pressed and return
`eventNotHandledErr` for one that is not theirs: without that, the Space handler would also toggle the window on a
Ctrl+Option+V press. The voice handler acts only on a press it positively reads as its own (`pressed_id`); main.py's Space
handler (`is_other_hotkey`) only steps aside for one it positively reads as another's, so it cannot be broken by this module.

`register(on_press)` -> (ok, message) and `unregister()` are the only entry points; tests replace them with fakes (nothing in a
test ever registers a real hotkey).
"""
import ctypes
import ctypes.util
import sys

KEYCODE_V, KEYCODE_M = 9, 46
MOD_OPTION, MOD_CONTROL = 1 << 11, 1 << 12      # Carbon modifier bits (not the NSEvent ones)
SIGNATURE, HOTKEY_ID = "ShVC", 2                 # voice control
MODE_SIGNATURE, MODE_HOTKEY_ID = "ShVM", 3       # voice mode
K_EVENT_NOT_HANDLED = -9874                      # eventNotHandledErr: let the next handler have the event


class _HotKeyID(ctypes.Structure):
    _fields_ = [("signature", ctypes.c_uint32), ("id", ctypes.c_uint32)]


class _TypeSpec(ctypes.Structure):
    _fields_ = [("eventClass", ctypes.c_uint32), ("eventKind", ctypes.c_uint32)]


_Handler = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)


def fourcc(value: str) -> int:
    return int.from_bytes(value.encode("ascii"), "big")


def pressed_id(carbon, event):
    """(signature, id) of the hotkey in this Carbon event, or None when it cannot be read."""
    try:
        carbon.GetEventParameter.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
                                             ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p]     # ByteCount is an unsigned long
        carbon.GetEventParameter.restype = ctypes.c_int32
        hk = _HotKeyID()
        status = carbon.GetEventParameter(event, fourcc("----"), fourcc("hkid"), None, ctypes.sizeof(hk), None, ctypes.byref(hk))
        return (hk.signature, hk.id) if status == 0 else None
    except Exception:
        return None


def is_other_hotkey(carbon, event, signature: str, hotkey_id: int) -> bool:
    """True only when the event is positively a different hotkey than (signature, hotkey_id). Used by main.py's Space handler,
    which keeps working as before when the event cannot be read. This module's own handler is stricter: it needs a positive match."""
    got = pressed_id(carbon, event)
    return got is not None and got != (fourcc(signature), hotkey_id)


class Hotkey:
    """One Carbon hotkey (Control+Option+<key>) with its own (signature, id). Its handler acts only on a press it
    positively reads as its own and lets every other press through."""

    def __init__(self, keycode: int, signature: str, hotkey_id: int):
        self.keycode, self.signature, self.hotkey_id = keycode, signature, hotkey_id
        self._lib = self._ref = self._handler_ref = self._callback = None

    def registered(self) -> bool:
        return self._ref is not None

    def register(self, on_press):
        """`on_press()` runs on the main queue. -> (ok, message). Registering twice replaces the first."""
        if sys.platform != "darwin":
            return False, "not macOS"
        self.unregister()
        try:
            carbon = ctypes.CDLL(ctypes.util.find_library("Carbon") or "/System/Library/Frameworks/Carbon.framework/Carbon")
            carbon.GetApplicationEventTarget.argtypes = []
            carbon.GetApplicationEventTarget.restype = ctypes.c_void_p
            carbon.InstallEventHandler.argtypes = [ctypes.c_void_p, _Handler, ctypes.c_uint32, ctypes.POINTER(_TypeSpec),
                                                   ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
            carbon.InstallEventHandler.restype = ctypes.c_int32
            carbon.RemoveEventHandler.argtypes = [ctypes.c_void_p]
            carbon.RemoveEventHandler.restype = ctypes.c_int32
            carbon.RegisterEventHotKey.argtypes = [ctypes.c_uint32, ctypes.c_uint32, _HotKeyID, ctypes.c_void_p,
                                                   ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
            carbon.RegisterEventHotKey.restype = ctypes.c_int32
            carbon.UnregisterEventHotKey.argtypes = [ctypes.c_void_p]
            carbon.UnregisterEventHotKey.restype = ctypes.c_int32
            target = carbon.GetApplicationEventTarget()
            if not target:
                return False, "GetApplicationEventTarget returned null"
            mine = (fourcc(self.signature), self.hotkey_id)

            def _handle(_next, event, _data):
                if pressed_id(carbon, event) != mine:
                    return K_EVENT_NOT_HANDLED      # only a press positively read as ours: a Space press must never start a recording
                try:
                    from AppKit import NSOperationQueue
                    NSOperationQueue.mainQueue().addOperationWithBlock_(on_press)
                except Exception:
                    try:
                        on_press()
                    except Exception:
                        pass
                return 0

            callback = _Handler(_handle)
            types = (_TypeSpec * 1)(_TypeSpec(fourcc("keyb"), 5))
            handler_ref = ctypes.c_void_p()
            status = carbon.InstallEventHandler(target, callback, 1, types, None, ctypes.byref(handler_ref))
            if status != 0:
                return False, f"InstallEventHandler status={status}"
            ref = ctypes.c_void_p()
            status = carbon.RegisterEventHotKey(self.keycode, MOD_OPTION | MOD_CONTROL, _HotKeyID(*mine),
                                                target, 0, ctypes.byref(ref))
            if status != 0:
                try:
                    carbon.RemoveEventHandler(handler_ref)
                except Exception:
                    pass
                return False, f"RegisterEventHotKey status={status}"
            self._lib, self._ref, self._handler_ref, self._callback = carbon, ref, handler_ref, callback
            return True, "Carbon RegisterEventHotKey active"
        except Exception as e:
            return False, str(e)

    def unregister(self) -> None:
        """Safe to call at any time, also when nothing is registered."""
        try:
            if self._lib is not None and self._ref is not None:
                self._lib.UnregisterEventHotKey(self._ref)
            if self._lib is not None and self._handler_ref is not None:
                self._lib.RemoveEventHandler(self._handler_ref)
        except Exception:
            pass
        self._lib = self._ref = self._handler_ref = self._callback = None


VOICE = Hotkey(KEYCODE_V, SIGNATURE, HOTKEY_ID)                     # Ctrl+Option+V: voice control
MODE = Hotkey(KEYCODE_M, MODE_SIGNATURE, MODE_HOTKEY_ID)            # Ctrl+Option+M: voice mode


def registered() -> bool:
    return VOICE.registered()


def register(on_press):
    """Register Ctrl+Option+V; `on_press()` runs on the main queue. -> (ok, message). Registering twice replaces the first."""
    return VOICE.register(on_press)


def unregister() -> None:
    """Safe to call at any time, also when nothing is registered."""
    VOICE.unregister()
