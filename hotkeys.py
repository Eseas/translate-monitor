"""System-wide hotkeys through Carbon's RegisterEventHotKey.

Unlike watching every key press (NSEvent global monitors), a registered hotkey needs no
Accessibility / Input Monitoring permission: macOS only tells us when our own combination is pressed.
Call register() on the main thread once the Cocoa app is running.
"""
import ctypes

_carbon = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")

MODIFIERS = {"cmd": 0x0100, "shift": 0x0200, "alt": 0x0800, "opt": 0x0800, "ctrl": 0x1000}
MOD_SYMBOL = {"ctrl": "⌃", "alt": "⌥", "opt": "⌥", "shift": "⇧", "cmd": "⌘"}
# ANSI virtual key codes
KEYCODES = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9, "b": 11, "q": 12,
    "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23,
    "9": 25, "7": 26, "8": 28, "0": 29, "o": 31, "u": 32, "i": 34, "p": 35, "l": 37, "j": 38, "k": 40,
    "n": 45, "m": 46,
}


def _fourcc(s):
    return int.from_bytes(s.encode(), "big")


class EventTypeSpec(ctypes.Structure):
    _fields_ = [("eventClass", ctypes.c_uint32), ("eventKind", ctypes.c_uint32)]


class EventHotKeyID(ctypes.Structure):
    _fields_ = [("signature", ctypes.c_uint32), ("id", ctypes.c_uint32)]


HANDLER = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)

_carbon.GetApplicationEventTarget.restype = ctypes.c_void_p
_carbon.InstallEventHandler.argtypes = [ctypes.c_void_p, HANDLER, ctypes.c_ulong, ctypes.POINTER(EventTypeSpec),
                                        ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
_carbon.InstallEventHandler.restype = ctypes.c_int32
_carbon.RegisterEventHotKey.argtypes = [ctypes.c_uint32, ctypes.c_uint32, EventHotKeyID, ctypes.c_void_p,
                                        ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
_carbon.RegisterEventHotKey.restype = ctypes.c_int32
_carbon.UnregisterEventHotKey.argtypes = [ctypes.c_void_p]
_carbon.GetEventParameter.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
                                      ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p]
_carbon.GetEventParameter.restype = ctypes.c_int32

SIGNATURE = _fourcc("TMhk")
_actions = {}      # hotkey id -> callable
_refs = []         # registered hotkeys, kept for unregister
_handler = None    # the C callback must stay referenced


def parse(combo):
    """'ctrl+alt+r' -> (keycode, modifier mask). Raises ValueError if it can't be used."""
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    if not parts or parts[-1] not in KEYCODES:
        raise ValueError(f"알 수 없는 키: {combo}")
    mods = 0
    for p in parts[:-1]:
        if p not in MODIFIERS:
            raise ValueError(f"알 수 없는 보조키: {p}")
        mods |= MODIFIERS[p]
    if not mods:
        raise ValueError(f"보조키(ctrl/alt/shift/cmd)가 하나는 있어야 합니다: {combo}")
    return KEYCODES[parts[-1]], mods


def label(combo):
    """'ctrl+alt+r' -> '⌃⌥R'"""
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    return "".join(MOD_SYMBOL.get(p, "") for p in parts[:-1]) + parts[-1].upper()


@HANDLER
def _on_event(_call, event, _data):
    hk = EventHotKeyID()
    if _carbon.GetEventParameter(event, _fourcc("----"), _fourcc("hkid"), None,
                                 ctypes.sizeof(hk), None, ctypes.byref(hk)) == 0:
        fn = _actions.get(hk.id)
        if fn:
            try:
                fn()
            except Exception as e:  # never let an exception cross into Carbon
                print(f"hotkey action failed: {e}", flush=True)
    return 0


def register(bindings):
    """bindings: {combo: callable}. Replaces earlier ones. Returns {combo: error message} for failures."""
    global _handler
    target = _carbon.GetApplicationEventTarget()
    if _handler is None:
        spec = EventTypeSpec(_fourcc("keyb"), 5)  # kEventClassKeyboard, kEventHotKeyPressed
        ref = ctypes.c_void_p()
        err = _carbon.InstallEventHandler(target, _on_event, 1, ctypes.byref(spec), None, ctypes.byref(ref))
        if err:
            return {c: f"핸들러 설치 실패 ({err})" for c in bindings}
        _handler = _on_event
    for r in _refs:
        _carbon.UnregisterEventHotKey(r)
    _refs.clear()
    _actions.clear()
    errors = {}
    for i, (combo, fn) in enumerate(bindings.items(), start=1):
        try:
            code, mods = parse(combo)
        except ValueError as e:
            errors[combo] = str(e)
            continue
        ref = ctypes.c_void_p()
        err = _carbon.RegisterEventHotKey(code, mods, EventHotKeyID(SIGNATURE, i), target, 0, ctypes.byref(ref))
        if err:
            errors[combo] = f"다른 앱이 이미 쓰는 조합일 수 있습니다 ({err})"
            continue
        _refs.append(ref)
        _actions[i] = fn
    return errors
