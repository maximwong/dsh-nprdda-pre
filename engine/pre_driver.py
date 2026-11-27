"""Windows desktop adapter for the Chinese NPR-DDA S.2D-Pre V1.1."""
import ctypes
import json
import os
import re
import subprocess
import time
from pathlib import Path

import numpy as np
import win32con
import win32gui
import win32process
from PIL import Image, ImageGrab
from pywinauto import Desktop, keyboard, mouse
from pywinauto.findwindows import ElementNotFoundError


TITLE = "NPR-DDA S.2D-Pre V1.1"
ASSETS = Path(__file__).resolve().parent / "ribbon"
HEADERS = ["X1(m)", "Y1(m)", "X2(m)", "Y2(m)"]
RIBBON_AREAS = {
    "file": (0, 15, 120, 110),
    "geometry": (20, 16, 230, 110),
    "create-segments": (125, 47, 425, 205),
    "open": (0, 53, 205, 142),
    "save-as": (0, 99, 205, 217),
}


def locate_exe():
    configured = os.environ.get("NPRDDA_PRE_EXE")
    if not configured:
        settings = Path(os.environ.get("NPRDDA_HOME", Path(__file__).resolve().parents[1])) / "settings.json"
        if settings.is_file():
            configured = json.loads(settings.read_text(encoding="utf-8"))["pre_exe"]
    if not configured or not Path(configured).is_file():
        raise RuntimeError("请先运行 setup.ps1，并指定现有 Pre V1.1 的完整 exe 路径")
    return Path(configured).resolve()


def wait_for(predicate, description, timeout=10):
    limit = time.monotonic() + timeout
    while time.monotonic() < limit:
        try:
            result = predicate()
            if result is not None and result is not False:
                return result
        except ElementNotFoundError:
            pass
        time.sleep(0.15)
    raise RuntimeError(f"等待超时 · {description}")


class Pre:
    def __init__(self):
        # Pillow's capture and Win32 coordinates must use the same DPI context.
        ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        self.desktop = Desktop(backend="uia")
        exe = locate_exe()
        self.process = subprocess.Popen([str(exe)], cwd=exe.parent, stdout=subprocess.DEVNULL)
        self.pid = self.process.pid
        self.window = wait_for(
            lambda: self.desktop.window(process=self.pid, title=TITLE, visible_only=True)
            .wrapper_object(),
            f"启动 {TITLE}",
            timeout=20,
        )
        try:
            self.window.set_focus()
        except Exception:
            # Windows may require the operator to activate a background-launched window.
            pass
        if not self.is_foreground():
            try:
                self.activate_new_window()
            except (OSError, RuntimeError):
                # Let the operator activate the same window if desktop input is unavailable.
                pass
        wait_for(self.is_foreground, f"请将新打开的 Pre 窗口置前 · PID {self.pid}", timeout=25)

    def activate_new_window(self):
        """Click only the newly opened window's own title bar if Windows allows it."""
        hwnd = self.window.handle
        flags = win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE
        win32gui.SetWindowPos(hwnd, win32con.HWND_TOPMOST, 0, 0, 0, 0, flags)
        try:
            left, top, right, _ = win32gui.GetWindowRect(hwnd)
            scale = ctypes.windll.user32.GetDpiForWindow(hwnd) / 96
            point = ((left + right) // 2, top + round(19 * scale))
            target = win32gui.WindowFromPoint(point)
            if target == hwnd:
                mouse.click(coords=point)
        finally:
            win32gui.SetWindowPos(hwnd, win32con.HWND_NOTOPMOST, 0, 0, 0, 0, flags)

    def is_foreground(self):
        handle = win32gui.GetForegroundWindow()
        return bool(handle and win32process.GetWindowThreadProcessId(handle)[1] == self.pid)

    def foreground(self):
        if not self.is_foreground():
            raise RuntimeError(f"Pre 窗口失去前台焦点 · PID {self.pid}")

    def capture(self):
        self.foreground()
        left, top, right, bottom = win32gui.GetWindowRect(self.window.handle)
        frame = ImageGrab.grab(
            bbox=(left, top, right, bottom), all_screens=True, include_layered_windows=True
        )
        return frame, (left, top)

    def click_at(self, x, y, double=False):
        self.foreground()
        target = win32gui.WindowFromPoint((x, y))
        if not target or win32process.GetWindowThreadProcessId(target)[1] != self.pid:
            raise RuntimeError(f"点击位置被其他窗口遮挡 · ({x}, {y})")
        action = mouse.double_click if double else mouse.click
        action(coords=(x, y))

    def click(self, control, double=False):
        centre = control.rectangle().mid_point()
        self.click_at(centre.x, centre.y, double=double)

    def send(self, keys):
        self.foreground()
        keyboard.send_keys(keys, pause=0.045, vk_packet=False)

    def ribbon_location(self, name):
        current, (left, top) = self.capture()
        frame = np.asarray(current.convert("RGB"), dtype=np.int16)
        scale = ctypes.windll.user32.GetDpiForWindow(self.window.handle) / 96
        best = (float("inf"), None, None)
        # Pre renders the File button with different gradients across its window states.
        variants = ("file", "file-maximized") if name == "file" else (name,)
        for variant in variants:
            with Image.open(ASSETS / (variant + ".png")) as template:
                for ratio in dict.fromkeys((scale, 1.0)):
                    if ratio <= 0:
                        continue
                    x0, y0, x1, y1 = (round(value * ratio) for value in RIBBON_AREAS[name])
                    match = self.match_ribbon_area(frame[y0:y1, x0:x1], template, ratio)
                    if match is not None and match[0] < best[0]:
                        error, x, y = match
                        best = (error, left + x0 + x, top + y0 + y)
        return best

    @staticmethod
    def match_ribbon_area(area, template, ratio):
        width = round(template.width * ratio)
        height = round(template.height * ratio)
        h, w = area.shape[:2]
        if width >= w or height >= h:
            return None
        pixels = np.asarray(
            template.resize((width, height), Image.Resampling.BILINEAR), dtype=np.int16
        )
        ys = range(1, height, max(2, height // 9))
        xs = range(1, width, max(2, width // 11))
        score = np.zeros((h - height + 1, w - width + 1), dtype=np.float32)
        for dy in ys:
            for dx in xs:
                roi = area[dy : dy + score.shape[0], dx : dx + score.shape[1]]
                score += np.abs(roi - pixels[dy, dx]).mean(axis=2)
        y, x = np.unravel_index(score.argmin(), score.shape)
        error = score[y, x] / (len(ys) * len(xs))
        return error, int(x) + width // 2, int(y) + height // 2

    def ribbon(self, name):
        """Match the current raster only for SARibbon controls without UIA."""
        # Popup labels use slightly different shading when Qt selects its first row.
        limit = 19 if name in ("open", "save-as") else 13
        for _ in range(4):
            error, x, y = self.ribbon_location(name)
            if error <= limit:
                self.click_at(x, y)
                return
            time.sleep(0.25)
        raise RuntimeError(f"当前窗口图像未匹配到控件 {name} · 图像差 {error:.2f}")

    def find_id(self, suffix, control_type):
        return next(
            (c for c in self.window.descendants(control_type=control_type)
             if c.element_info.automation_id.endswith(suffix) and c.is_visible()),
            None,
        )

    def table(self):
        return wait_for(
            lambda: self.find_id(".tableViewPolyline", "Table"), "多段线属性表", timeout=6
        )

    def cells(self):
        table = self.table()
        children = table.children()
        headers = [c.element_info.name for c in children if c.element_info.control_type == "Header"]
        if headers[:4] != HEADERS:
            raise RuntimeError(f"Pre 线段表列标题与预期不符 · {headers}")
        return [c for c in children if c.element_info.control_type == "DataItem"]

    def read_rows(self):
        cells = self.cells()
        return [[cell.element_info.name for cell in cells[i:i + 4]]
                for i in range(0, len(cells), 4)]

    def create_segment_object(self):
        try:
            self.ribbon("create-segments")
        except RuntimeError as error:
            if "图像未匹配" not in str(error):
                raise
            self.ribbon("geometry")
            self.ribbon("create-segments")
        wait_for(lambda: len(self.cells()) == 4, "新线段的初始数据")
        add = wait_for(lambda: self.find_id(".pushButtonAddPoint", "Button"), "新增线段按钮")
        self.click(add)
        wait_for(lambda: len(self.cells()) == 8, "第二条线段")

    def set_cells(self, segments, *, changes_only=False):
        planned = [value for row in segments for value in row]
        if len(self.cells()) != len(planned):
            raise RuntimeError("编辑前线段表行数与任务不符")
        for index, value in enumerate(planned):
            if changes_only and index != 6:
                continue
            cell = self.cells()[index]
            text = cell.element_info.name
            if text and float(text) == value:
                continue
            self.click(cell)
            numeric_text = format(value, ".15g").replace("+", "{+}")
            self.send("{F2}^a" + numeric_text + "{ENTER}")
            time.sleep(0.18)
            entered = self.cells()[index].element_info.name
            if not entered or abs(float(entered) - value) > 0.0005:
                raise RuntimeError(f"第 {index + 1} 个坐标提交失败 · {entered!r}")
        commit = wait_for(
            lambda: self.find_id(".MGGeoSegementPropertyWidget.ToolButtonSave", "Button"),
            "线段属性确认按钮",
        )
        self.click(commit)

    def dialog(self, title_pattern):
        def foreground_dialog():
            handle = win32gui.GetForegroundWindow()
            if (handle and win32process.GetWindowThreadProcessId(handle)[1] == self.pid
                    and win32gui.GetClassName(handle) == "#32770"
                    and re.fullmatch(title_pattern, win32gui.GetWindowText(handle))):
                return Desktop(backend="win32").window(handle=handle)
            return None

        return wait_for(
            foreground_dialog,
            title_pattern,
        )

    def confirm_file_action(self, expected):
        def notification():
            handle = win32gui.GetForegroundWindow()
            if (handle and handle != self.window.handle
                    and win32process.GetWindowThreadProcessId(handle)[1] == self.pid
                    and win32gui.GetWindowText(handle) == "提示"):
                return handle
            return None

        handle = wait_for(notification, f"Pre 提示「{expected}」")
        panel = self.desktop.window(handle=handle)
        label = panel.child_window(auto_id="qt_msgbox_label", control_type="Text").wrapper_object()
        if label.window_text() != expected:
            raise RuntimeError(f"Pre 文件操作提示 · {label.window_text()}")
        confirm = panel.child_window(title="OK", control_type="Button").wrapper_object()
        self.click(confirm)
        wait_for(lambda: not win32gui.IsWindow(handle), "成功提示关闭")

    def file_action(self, command, path):
        if command == "save-as" and path.exists():
            raise RuntimeError(f"另存路径已经存在 · {path}")
        self.ribbon("file")
        time.sleep(0.25)
        self.ribbon(command)
        dialog = self.dialog(".*保存.*文件.*" if command == "save-as" else ".*打开.*文件.*")
        dialog_handle = dialog.handle
        field_id = "1001" if command == "save-as" else "1148"
        accessible_dialog = self.desktop.window(handle=dialog_handle)
        field = accessible_dialog.child_window(auto_id=field_id, control_type="Edit").wrapper_object()
        self.click(field)
        field.set_edit_text(str(path))
        if field.get_value() != str(path):
            raise RuntimeError("Pre 文件对话框未回显完整路径")
        submit = dialog.child_window(control_id=1, class_name="Button").wrapper_object()
        self.click(submit)
        wait_for(lambda: not win32gui.IsWindow(dialog_handle), "文件对话框关闭")
        self.confirm_file_action("保存成功！" if command == "save-as" else "导入成功！")

    def select_segment(self, path):
        tree = wait_for(
            lambda: next(iter(self.window.descendants(control_type="Tree")), None), "模型生成器树"
        )
        root = wait_for(
            lambda: next((c for c in tree.descendants(control_type="TreeItem")
                          if c.element_info.name == f"模型({path.name})"), None),
            f"已打开模型 {path.name}",
        )
        items = tree.descendants(control_type="TreeItem")
        geometry = next((c for c in items if c.element_info.name == "几何管理"), None)
        if geometry is None:
            root.expand()
            geometry = wait_for(
                lambda: next((c for c in tree.descendants(control_type="TreeItem")
                              if c.element_info.name == "几何管理"), None),
                "几何管理",
            )
        segment = next((c for c in items if c.element_info.name == "线段"), None)
        if segment is None and not geometry.is_expanded():
            geometry.expand()
        segment = wait_for(
            lambda: next((c for c in tree.descendants(control_type="TreeItem")
                          if c.element_info.name == "线段"), None),
            "打开的线段对象",
        )
        self.click(segment)
        return self.read_rows()

    def open(self, path):
        if not path.is_file():
            raise RuntimeError(f"找不到要打开的模型 · {path}")
        self.file_action("open", path)
        return self.select_segment(path)

    def save_as(self, path):
        self.file_action("save-as", path)
        wait_for(lambda: path.is_file() and path.stat().st_size > 0, f"原生文件写入 {path.name}")

    def fit_view(self):
        button = wait_for(
            lambda: next((c for c in self.window.descendants(control_type="Button")
                          if c.element_info.name == "缩放到窗口大小" and c.is_visible()), None),
            "适应窗口按钮",
            timeout=3,
        )
        self.click(button)
        time.sleep(0.30)

    def close(self):
        if win32gui.IsWindow(self.window.handle):
            win32gui.PostMessage(self.window.handle, win32con.WM_CLOSE, 0, 0)
