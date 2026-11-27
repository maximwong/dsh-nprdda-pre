# NPR-DDA Pre for DeepSeek Harness

在 Windows 上从 DeepSeek Harness 调用 NPR-DDA S.2D-Pre V1.1，绘制、修改并另存可编辑的二维岩坡剖面。每个模型由 Pre 写出 `.GM2D`，随后在独立 Pre 进程里重开并回读原生坐标。

## 安装

需要 Windows、Python 3.13、DeepSeek Harness，以及单独获得的中文版 NPR-DDA S.2D-Pre V1.1。准备本地执行器时，在 PowerShell 中运行以下命令，并把示例路径替换为自己的 Pre 程序。

```powershell
git clone https://github.com/maximwong/dsh-nprdda-pre.git
Set-Location dsh-nprdda-pre
.\setup.ps1 -PreExe 'C:\path\to\NPR-DDA S.2D-Pre V1.1.exe'
dsh plugin --profile desktop add github:maximwong/dsh-nprdda-pre#v0.1.1
```

桌面版用户也可在「插件 → 添加插件」粘贴 `github:maximwong/dsh-nprdda-pre#v0.1.1`。如果 `dsh` 未加入 PATH，可用桌面安装目录中 `resources\runtime\cli\bin\dsh.cmd` 的完整路径。使用 Web 界面时将 `desktop` 改为实际运行的 profile，例如 `web`。安装后重启 Harness。

对于支持「发现」的 Harness，可添加此插件的索引源。

```text
https://raw.githubusercontent.com/maximwong/dsh-nprdda-pre/main/market/index.json
```

执行器、Python 环境和设置放在 `%LOCALAPPDATA%\NPRDDA-Pre`。任务文件位于该目录的 `jobs` 下。如需自定义位置，可在安装时传入 `-InstallHome` 并为启动 Harness 的进程设置同一路径的 `NPRDDA_HOME`。安装脚本会从配置的 Python 软件源安装依赖。Harness 通过本地 stdio 启动解释器，绘图会占用已解锁的 Windows 前台桌面，并在任务目录写入模型和回读记录。

## 工具

| Harness 工具 | 用途 |
| --- | --- |
| `mcp__nprdda_pre__draw_slope` | 指定坡高、坡角、平台宽和文件名，创建、另存并验证模型 |
| `mcp__nprdda_pre__revise_model` | 从已通过验证的模型副本修改坡角，另存并验证新模型 |
| `mcp__nprdda_pre__get_job_status` | 查询任务进度、错误、模型、预览和坐标回读记录 |

> 用 NPR-DDA Pre 画一个高 12 米、坡角 55°、坡脚平台宽 4 米的剖面。确认回读通过后，把坡角改为 50° 另存，返回两个任务编号和模型路径。

单位为 `m` 和 `deg`。`geometry_verified` 表示已用 Pre 重新打开，并校核坡面、平台的端点与连接关系。结果是可编辑的开放折线几何。Solver、材料、离散单元、边界、荷载和 Post 属于后续范围。

本机验收使用 DeepSeek Harness `0.2.1-rc.2`。可指定桌面自带的 `dsh.cmd` 通过实际 Harness 工具运行时复验。

```powershell
py -3.13 verify.py --dsh-cli 'C:\path\to\resources\runtime\cli\bin\dsh.cmd' --native
```

## English

Windows bundle for drawing and revising editable slope profiles in the Chinese NPR-DDA S.2D-Pre V1.1 desktop application. Run `setup.ps1` with your installed Pre executable, then add the GitHub bundle to Harness. The tools save native `.GM2D` files and reopen them for coordinate verification. The separately installed Windows application and an unlocked desktop session are required.
