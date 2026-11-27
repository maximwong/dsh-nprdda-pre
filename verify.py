"""Dispatch the three tools through the installed DeepSeek Harness registry."""
import argparse
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PATCH = HERE / "cordis.patch.yml"


def verify(cli, install_home, run_native):
    root = cli.resolve().parents[4]
    electron = root / "DeepSeek Harness.exe"
    asar = root / "resources" / "app.asar"
    launcher = asar / "dsh" / "node_modules" / "@deepseek-ai" / "dsh-desktop-host" / "lib" / "cli.js"
    if not (electron.is_file() and asar.is_file() and cli.is_file()):
        raise FileNotFoundError("请指定 DeepSeek Harness 桌面安装目录下的 dsh.cmd")
    if not (install_home / "settings.json").is_file():
        raise FileNotFoundError("请先运行 setup.ps1")
    (HERE / ".local").mkdir(exist_ok=True)
    report = HERE / ".local" / "dsh-acceptance.json"
    log_path = HERE / ".local" / "dsh-verification.log"
    with tempfile.TemporaryDirectory(prefix="nprdda-dsh-") as directory:
        temporary = Path(directory)
        result_path = temporary / "result.json"
        probe = temporary / "probe.yml"
        probe.write_text(json.dumps([{"insert": [{
            "id": "nprdda-pre-check", "name": (HERE / "check.mjs").as_posix(),
            "config": {"reportPath": str(result_path), "runNative": run_native},
        }]}]), encoding="utf-8")
        env = os.environ.copy()
        env.pop("DEEPSEEK_API_KEY", None)
        env.update({
            "DSH_HOME": str(temporary / "home"),
            "ELECTRON_RUN_AS_NODE": "1",
            "NPRDDA_HOME": str(install_home.resolve()),
        })
        with log_path.open("wb") as log, subprocess.Popen(
            [str(electron), "--expose-internals", str(launcher), "--profile", "sdk-minimal",
             "--patch", str(PATCH), "--patch", str(probe)],
            env=env, stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT,
        ) as runtime:
            try:
                deadline = time.monotonic() + (525 if run_native else 40)
                while time.monotonic() < deadline and runtime.poll() is None:
                    if result_path.is_file():
                        try:
                            result = json.loads(result_path.read_text(encoding="utf-8"))
                        except json.JSONDecodeError:
                            pass
                        else:
                            break
                    time.sleep(0.2)
                else:
                    raise RuntimeError(f"Harness 未返回验收结果 · {log_path}")
            finally:
                runtime.stdin.close()
                try:
                    runtime.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    runtime.terminate()
                    runtime.wait(timeout=5)
    if not result["ok"]:
        raise RuntimeError(result["error"])
    report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(report)
    for name in ("A", "B"):
        if name in result:
            print(name, result[name]["job_id"], result[name]["measured"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsh-cli", type=Path, required=True)
    parser.add_argument("--install-home", type=Path,
                        default=Path(os.environ["LOCALAPPDATA"]) / "NPRDDA-Pre")
    parser.add_argument("--native", action="store_true", help="通过实际 Pre 生成并验证 A/B")
    args = parser.parse_args()
    verify(args.dsh_cli, args.install_home, args.native)
