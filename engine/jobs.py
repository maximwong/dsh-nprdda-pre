"""Local job storage, previews and geometry readback."""
import hashlib
import json
import os
import re
import shutil
import tempfile
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import pythoncom
import win32event

os.environ.setdefault("MPLCONFIGDIR", str(Path(tempfile.gettempdir()) / "nprdda-matplotlib"))

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator

from geometry import Slope, check_label, check_readback
from pre_driver import Pre


DEFAULT_ROOT = Path(os.environ.get("NPRDDA_HOME", Path(__file__).resolve().parents[1])) / "jobs"


def timestamp():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def write_json(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


@contextmanager
def desktop_lock():
    mutex = win32event.CreateMutex(None, False, r"Local\RootLift-NPRDDA-Pre-Desktop")
    try:
        result = win32event.WaitForSingleObject(mutex, 60_000)
        if result not in (win32event.WAIT_OBJECT_0, win32event.WAIT_ABANDONED):
            raise RuntimeError("桌面执行器当前有其他任务，请稍后重试")
        try:
            yield
        finally:
            win32event.ReleaseMutex(mutex)
    finally:
        mutex.Close()


def draw_preview(path, name, slope):
    (left, _, _, _), (_, _, right, top) = slope.segments()
    fig = Figure(figsize=(8.2, 6.2), layout="constrained", facecolor="#f2f7fa")
    FigureCanvasAgg(fig)
    ax = fig.subplots()
    ax.set_facecolor("#ffffff")
    ax.set_aspect("equal", adjustable="box")
    ax.set_title(f"{name} | Slope profile", loc="left", fontweight="bold", pad=13)
    ax.set_xlabel("Horizontal distance x (m)")
    ax.set_ylabel("Elevation y (m)")
    ax.xaxis.set_major_locator(MaxNLocator(nbins=7))
    ax.yaxis.set_major_locator(MaxNLocator(nbins=6))
    ax.grid(color="#dce7ef")
    ax.set_axisbelow(True)
    ax.plot([left, 0, right], [0, 0, top], "-o", color="#135b79", linewidth=3, zorder=4)
    ax.plot([0, right, right], [0, 0, top], "--", color="#8da8ba", linewidth=1)
    ax.annotate("Toe (0, 0)", (0, 0), xytext=(5, -18), textcoords="offset points")
    ax.annotate(f"Crest ({right:.6g}, {top:.6g})", (right, top),
                xytext=(-6, 9), textcoords="offset points", ha="right")
    ax.text(left / 2, 0, f"Platform {slope.platform_width:.6g} m",
            ha="center", va="bottom", color="#1c4660")
    ax.text(right, top / 2, f"  Height {slope.height:.6g} m", va="center", color="#1c4660")
    ax.text(right * 0.20, top * 0.08, f"{slope.angle:.6g}°", color="#1c4660")
    pad = max(top, right, -left)
    ax.set_xlim(left - pad * 0.12, right + pad * 0.33)
    ax.set_ylim(-pad * 0.14, top + pad * 0.16)
    fig.savefig(path, dpi=150)


class Jobs:
    def __init__(self, root=None):
        self.root = Path(root or os.environ.get("NPRDDA_JOB_ROOT") or DEFAULT_ROOT).resolve()

    def get(self, job_id):
        if not isinstance(job_id, str) or not re.fullmatch(r"[0-9a-f]{12}", job_id):
            raise ValueError("job_id 应为 12 位十六进制任务编号")
        manifest = self.root / job_id / "job.json"
        if not manifest.is_file():
            raise ValueError(f"找不到任务 {job_id}")
        return read_json(manifest)

    def revise(self, model_id, angle, angle_unit, output_name):
        if angle_unit != "deg":
            raise ValueError("修改坡角时 angle_unit 必须为 deg")
        parent = self.get(model_id)
        if parent["status"] != "geometry_verified":
            raise ValueError("只可修改本插件已经原生回读验证的几何")
        source_slope = Slope(**parent["parameters"])
        slope = replace(source_slope, angle=angle)
        return self.run(slope, output_name, parent=parent)

    def run(self, slope, output_name, parent=None):
        name = check_label(output_name)
        job_id = uuid4().hex[:12]
        folder = self.root / job_id
        folder.mkdir(parents=True, exist_ok=False)
        manifest = folder / "job.json"
        model_path = folder / f"{name}.GM2D"
        preview = folder / "preview.png"
        record = {
            "job_id": job_id,
            "parent_model_id": parent["job_id"] if parent else None,
            "parameters": asdict(slope),
            "status": "running",
            "step": "preview",
            "error": None,
            "files": {"job": str(manifest)},
            "created_at": timestamp(),
        }

        def stage(step):
            record["step"] = step
            record["updated_at"] = timestamp()
            write_json(manifest, record)

        ui = None
        stage("preview")
        try:
            draw_preview(preview, name, slope)
            record["files"]["preview"] = str(preview)
            stage("wait_for_desktop")
            with desktop_lock():
                pythoncom.CoInitializeEx(pythoncom.COINIT_MULTITHREADED)
                try:
                    stage("launch_pre")
                    ui = Pre()
                    record["write_pid"] = ui.pid
                    if parent:
                        stage("open_parent_copy")
                        parent_id = parent["job_id"]
                        original = self.root / parent_id / Path(parent["files"]["model"]).name
                        if sha256(original) != parent["model_sha256"]:
                            raise RuntimeError("原模型已变更，请重新创建基准模型")
                        copy_path = folder / "input-parent.GM2D"
                        shutil.copyfile(original, copy_path)
                        check_readback(Slope(**parent["parameters"]), ui.open(copy_path))
                    else:
                        stage("create_geometry_object")
                        ui.create_segment_object()
                    stage("edit_geometry")
                    ui.set_cells(slope.segments(), changes_only=bool(parent))
                    stage("save_native")
                    ui.save_as(model_path)
                    record["files"]["model"] = str(model_path)
                    record["model_sha256"] = sha256(model_path)
                    ui.close()
                    ui = None
                    stage("reopen_native")
                    ui = Pre()
                    record["readback_pid"] = ui.pid
                    rows = ui.open(model_path)
                    stage("verify_coordinates")
                    record["displayed_rows"] = rows
                    result = check_readback(slope, rows)
                    result["file"] = str(model_path)
                    result["model_sha256"] = record["model_sha256"]
                    if parent:
                        if sha256(original) != parent["model_sha256"]:
                            raise RuntimeError("生成新版本时原文件发生变化")
                        result["parent_sha256"] = parent["model_sha256"]
                        result["changed_fields"] = ["angle"] if (
                            slope.angle != parent["parameters"]["angle"]
                        ) else []
                    evidence = folder / "verification.json"
                    write_json(evidence, result)
                    record["files"]["verification"] = str(evidence)
                    try:
                        ui.fit_view()
                        image = folder / "pre-reopen.png"
                        ui.capture()[0].save(image)
                        record["files"]["pre_reopen"] = str(image)
                    except (OSError, RuntimeError) as error:
                        record["screenshot_error"] = str(error)
                    ui.close()
                    ui = None
                finally:
                    if ui is not None and ui.is_foreground():
                        try:
                            image = folder / "pre-error.png"
                            ui.capture()[0].save(image)
                            record["files"]["pre_error"] = str(image)
                        except (OSError, RuntimeError):
                            pass
                    pythoncom.CoUninitialize()
            record["status"] = "geometry_verified"
            stage("completed")
        except Exception as error:
            record["status"] = "failed"
            record["error"] = {"type": type(error).__name__, "message": str(error)}
            if ui is not None:
                record["inspection_pid"] = ui.pid
            stage(record["step"])
        return record
