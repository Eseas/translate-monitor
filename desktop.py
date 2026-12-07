"""Desktop app: a floating overlay next to the watched region, plus a detail panel.

Run:  .venv/bin/python desktop.py   (or open "Translate Monitor.app")
"""
import json
import os
import threading
import time

import AppKit
import webview
from PyObjCTools import AppHelper

import app
import hotkeys

HERE = os.path.dirname(os.path.abspath(__file__))
ICON = os.path.join(HERE, "assets", "icon.png")
STORAGE = os.path.expanduser("~/Library/Application Support/TranslateMonitor")
GAP = 6
NS_WINDOW_SHARING_NONE = 0  # hide our windows from screen capture, so we never OCR ourselves

overlay = None
labels = None
panel = None
panel_visible = False
selector = None       # full-screen layer for dragging out a region
prev_app = None       # app that was in front before the selector took focus
hidden = False        # running in the background: no windows, only the menu bar icon
paused_by_hide = False  # reading was paused because we went to the background
status_item = None
menu_target = None


def ns(win):
    return win.native if win else None


def primary_height():
    return AppKit.NSScreen.screens()[0].frame().size.height


def screen_for(x, y):
    """NSScreen containing a point given in top-left-origin global coordinates."""
    ph = primary_height()
    for s in AppKit.NSScreen.screens():
        f = s.frame()
        top = ph - (f.origin.y + f.size.height)
        if f.origin.x <= x < f.origin.x + f.size.width and top <= y < top + f.size.height:
            return s
    return AppKit.NSScreen.mainScreen()


def place_overlay(region):
    """Put the overlay just below the region (above it, or inside it, if there's no room)."""
    w = ns(overlay)
    if w is None:
        return
    ph = primary_height()
    h = w.frame().size.height
    if region:
        scr = screen_for(region["left"] + region["width"] / 2, region["top"] + region["height"] / 2).visibleFrame()
        s_top = ph - (scr.origin.y + scr.size.height)
        s_bottom = s_top + scr.size.height
        width = min(max(region["width"], 460), scr.size.width)
        x = min(max(region["left"], scr.origin.x), scr.origin.x + scr.size.width - width)
        top = region["top"] + region["height"] + GAP
        if top + h > s_bottom:
            top = region["top"] - h - GAP
            if top < s_top:
                top = region["top"] + region["height"] - h
    else:
        scr = AppKit.NSScreen.mainScreen().visibleFrame()
        width = 560
        x = scr.origin.x + (scr.size.width - width) / 2
        top = ph - (scr.origin.y + scr.size.height) + 40
    w.setFrame_display_(AppKit.NSMakeRect(x, ph - top - h, width, h), True)
    print(f"overlay placed: region={region} -> x={x} top={top} w={width} h={h}; frame={w.frame()}", flush=True)


def screen_under_mouse():
    p = AppKit.NSEvent.mouseLocation()  # bottom-left origin
    for s in AppKit.NSScreen.screens():
        if AppKit.NSPointInRect(p, s.frame()):
            return s
    return AppKit.NSScreen.mainScreen()


def screen_region(scr):
    """A screen's whole area as a region (top-left origin global points)."""
    f = scr.frame()
    return {"left": int(f.origin.x), "top": int(primary_height() - (f.origin.y + f.size.height)),
            "width": int(f.size.width), "height": int(f.size.height)}


def show_selector():
    """Dim the screen under the mouse and let the user drag out a region (select.html)."""
    global prev_app
    w = ns(selector)
    if w is None:
        return
    front = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
    if front and front.processIdentifier() != os.getpid():
        prev_app = front
    scr = screen_under_mouse()
    w.setLevel_(AppKit.NSScreenSaverWindowLevel)
    w.setFrame_display_(scr.frame(), True)
    AppKit.NSApp.activateIgnoringOtherApps_(True)
    w.makeKeyAndOrderFront_(None)
    f = w.frame()  # may have been kept below the menu bar
    ox, oy = f.origin.x, primary_height() - (f.origin.y + f.size.height)
    args = [ox, oy, hotkeys.label(app.hotkey_config()["full"]), screen_region(scr)]
    # evaluate_js waits for the page, so never call it on the main thread
    threading.Thread(target=selector.evaluate_js, args=(f"begin(...{json.dumps(args)})",), daemon=True).start()


def hide_selector():
    global prev_app
    w = ns(selector)
    if w is not None and w.isVisible():
        w.orderOut_(None)
        if prev_app is not None:  # give focus back to what you were using
            prev_app.activateWithOptions_(0)
    prev_app = None


def toggle_full_screen():
    """Watch the whole screen under the mouse; pressed again, go back to the region before."""
    hide_selector()
    full = screen_region(screen_under_mouse())
    cur, prev = app.config.get("region"), app.config.get("prev_region")
    if cur == full and prev and prev != full:
        app.set_region(prev)
    else:
        app.set_region(full)


def hide_windows():
    """Go to the background: hide every window, stop reading the screen, keep the menu bar icon."""
    global hidden, paused_by_hide, panel_visible
    hide_selector()
    for win in (overlay, labels, panel):
        w = ns(win)
        if w is not None:
            w.orderOut_(None)
    panel_visible = False
    if not hidden and not app.state["paused"]:
        app.set_paused(True)  # nothing is shown, so don't read the screen or pay for translations
        paused_by_hide = True
    hidden = True


def show_windows():
    global hidden, paused_by_hide
    if not hidden:
        return
    hidden = False
    for win in (labels, overlay):
        w = ns(win)
        if w is not None:
            w.orderFrontRegardless()
    place_labels(app.config.get("region"))
    place_overlay(app.config.get("region"))
    if paused_by_hide and app.state["paused"]:
        app.set_paused(False)
    paused_by_hide = False


def toggle_windows():
    show_windows() if hidden else hide_windows()


def toggle_pause():
    global paused_by_hide
    paused_by_hide = False  # paused/resumed by hand: leave it as the user set it
    app.toggle_pause()


def open_panel():
    global panel_visible
    show_windows()
    panel_visible = True
    panel.show()
    AppKit.NSApp.activateIgnoringOtherApps_(True)


def quit_app():
    os._exit(0)


class MenuTarget(AppKit.NSObject):
    """Receives the menu bar icon's menu actions; refreshes item titles each time the menu opens."""

    def menuNeedsUpdate_(self, menu):
        hk = {k: hotkeys.label(v) for k, v in app.hotkey_config().items()}
        titles = {
            "toggle": ("오버레이 보이기" if hidden else "오버레이 숨기기 (백그라운드)") + f"  {hk['hide']}",
            "pause": ("다시 읽기" if app.state["paused"] else "일시정지") + f"  {hk['pause']}",
            "region": f"영역 선택  {hk['region']}",
            "full": f"전체화면 전환  {hk['full']}",
        }
        for item in menu.itemArray():
            key = item.representedObject()
            if key in titles:
                item.setTitle_(titles[key])

    def toggle_(self, _):
        toggle_windows()

    def pause_(self, _):
        toggle_pause()

    def region_(self, _):
        show_windows()
        show_selector()

    def full_(self, _):
        show_windows()
        toggle_full_screen()

    def panel_(self, _):
        open_panel()

    def quit_(self, _):
        quit_app()


def setup_status_item():
    """Menu bar icon: the way back to the app when it runs in the background."""
    global status_item, menu_target
    status_item = AppKit.NSStatusBar.systemStatusBar().statusItemWithLength_(AppKit.NSVariableStatusItemLength)
    status_item.button().setTitle_("訳")
    status_item.button().setToolTip_("Translate Monitor")
    menu_target = MenuTarget.alloc().init()
    menu = AppKit.NSMenu.alloc().init()
    menu.setDelegate_(menu_target)
    for key, sel in (("toggle", "toggle:"), ("pause", "pause:"), (None, None), ("region", "region:"),
                     ("full", "full:"), ("panel", "panel:"), (None, None), ("quit", "quit:")):
        if key is None:
            menu.addItem_(AppKit.NSMenuItem.separatorItem())
            continue
        title = {"panel": "상세 창 열기", "quit": "Translate Monitor 종료"}.get(key, key)
        item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, sel, "")
        item.setTarget_(menu_target)
        item.setRepresentedObject_(key)
        menu.addItem_(item)
    status_item.setMenu_(menu)


def register_hotkeys():
    cfg = app.hotkey_config()
    actions = {
        "region": lambda: (show_windows(), show_selector()),
        "full": lambda: (show_windows(), toggle_full_screen()),
        "pause": toggle_pause,
        "hide": toggle_windows,
    }
    app.ui_actions.update({k: (lambda fn=fn: AppHelper.callAfter(fn)) for k, fn in actions.items()})
    errors = hotkeys.register({cfg[k]: fn for k, fn in actions.items()})
    app.hotkey_errors = errors
    for combo, msg in errors.items():
        print(f"hotkey {combo} not registered: {msg}", flush=True)
    print(f"hotkeys: {cfg}", flush=True)


def place_labels(region):
    """Cover the whole screen the region is on with the click-through label layer."""
    w = ns(labels)
    if w is None:
        return
    if region:
        scr = screen_for(region["left"] + region["width"] / 2, region["top"] + region["height"] / 2)
    else:
        scr = AppKit.NSScreen.mainScreen()
    w.setFrame_display_(scr.frame(), True)
    # macOS may keep it below the menu bar, so report where it actually ended up:
    # the page needs its top-left corner in global (top-left origin) coordinates
    f = w.frame()
    app.update(label_origin=[f.origin.x, primary_height() - (f.origin.y + f.size.height)])


def fit_height(height):
    """Resize the overlay to its content, keeping its top edge where it is."""
    w = ns(overlay)
    if w is None:
        return
    f = w.frame()
    vis = (w.screen() or AppKit.NSScreen.mainScreen()).visibleFrame()
    height = max(60, min(height, vis.size.height * 0.6))
    if abs(f.size.height - height) < 2:
        return
    top = f.origin.y + f.size.height
    w.setFrame_display_(AppKit.NSMakeRect(f.origin.x, top - height, f.size.width, height), True)


class Api:
    def fit(self, height):
        AppHelper.callAfter(fit_height, float(height))

    def toggle_panel(self):
        global panel_visible
        panel_visible = not panel_visible
        panel.show() if panel_visible else panel.hide()

    def pick_region(self):
        """Open the detail panel's screenshot picker."""
        global panel_visible
        panel_visible = True
        panel.show()
        panel.evaluate_js("document.getElementById('btnRegion').click()")

    def select_region(self):
        AppHelper.callAfter(show_selector)

    def select_done(self):
        AppHelper.callAfter(hide_selector)

    def toggle_full(self):
        AppHelper.callAfter(toggle_full_screen)

    def hide_app(self):
        AppHelper.callAfter(hide_windows)

    def quit(self):
        threading.Thread(target=lambda: (time.sleep(0.05), os._exit(0)), daemon=True).start()


def setup_native():
    for win in (overlay, labels, panel, selector):
        w = ns(win)
        if w is not None:
            w.setSharingType_(NS_WINDOW_SHARING_NONE)
    # float over full-screen apps (videos, games) and follow you across Spaces
    behavior = (AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
                | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary
                | AppKit.NSWindowCollectionBehaviorIgnoresCycle)
    lw = ns(labels)
    if lw is not None:
        lw.setIgnoresMouseEvents_(True)  # clicks go to the app underneath
        lw.setCollectionBehavior_(behavior)
        lw.setLevel_(AppKit.NSStatusWindowLevel)
        lw.setHasShadow_(False)
        lw.orderFrontRegardless()
    w = ns(overlay)
    if w is not None:
        w.setCollectionBehavior_(behavior)
        w.setLevel_(AppKit.NSStatusWindowLevel + 1)  # controls stay above the labels
        w.orderFrontRegardless()
    sw = ns(selector)
    if sw is not None:
        sw.setCollectionBehavior_(behavior)
        sw.setHasShadow_(False)
        sw.orderOut_(None)
    register_hotkeys()
    setup_status_item()
    if os.path.exists(ICON):
        AppKit.NSApp.setApplicationIconImage_(AppKit.NSImage.alloc().initWithContentsOfFile_(ICON))
    if not panel_visible:
        panel.hide()
    place_labels(app.config.get("region"))
    place_overlay(app.config.get("region"))


def watch_region():
    """Move the overlay whenever a new region is chosen."""
    last = app.config.get("region")
    while True:
        time.sleep(0.4)
        cur = app.config.get("region")
        if cur != last:
            last = cur
            AppHelper.callAfter(place_labels, cur)
            AppHelper.callAfter(place_overlay, cur)


def on_started():
    # native windows exist once the GUI loop is running
    for _ in range(50):
        if all(ns(x) is not None for x in (overlay, labels, panel, selector)):
            break
        time.sleep(0.1)
    AppHelper.callAfter(setup_native)
    watch_region()


def on_panel_closing():
    global panel_visible
    panel_visible = False
    panel.hide()
    return False  # hide instead of destroying it


def name_process():
    try:
        info = AppKit.NSBundle.mainBundle().infoDictionary()
        info["CFBundleName"] = "Translate Monitor"
    except Exception:
        pass


def main():
    global overlay, labels, panel, selector
    try:
        server = app.start_backend()
    except OSError:  # port busy: let the OS pick one
        app.PORT = 0
        server = app.start_backend()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://{app.HOST}:{server.server_address[1]}"

    name_process()
    api = Api()
    overlay = webview.create_window(
        "Translate Monitor", f"{url}/overlay", js_api=api,
        width=560, height=160, frameless=True, easy_drag=False, transparent=True,
        on_top=True, shadow=False, min_size=(320, 60), background_color="#000000",
    )
    labels = webview.create_window(
        "Translate Monitor Labels", f"{url}/labels",
        width=400, height=300, frameless=True, easy_drag=False, transparent=True,
        on_top=True, shadow=False, focus=False, background_color="#000000",
    )
    panel = webview.create_window(
        "Translate Monitor — 상세", f"{url}/", js_api=api,
        width=1100, height=820, hidden=True, min_size=(480, 400),
    )
    selector = webview.create_window(
        "Translate Monitor — 영역 선택", f"{url}/select", js_api=api,
        width=800, height=600, frameless=True, easy_drag=False, transparent=True,
        on_top=True, shadow=False, hidden=True, background_color="#000000",
    )
    panel.events.closing += on_panel_closing
    overlay.events.closed += lambda: os._exit(0)
    os.makedirs(STORAGE, exist_ok=True)
    webview.start(on_started, private_mode=False, storage_path=STORAGE)
    os._exit(0)


if __name__ == "__main__":
    main()
