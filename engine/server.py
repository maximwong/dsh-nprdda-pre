"""Start the NPR-DDA tools over MCP stdio, or run the same actions locally."""
import argparse
import asyncio
import json
from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from geometry import Slope
from jobs import Jobs

Length = Annotated[float, Field(strict=True, allow_inf_nan=False, gt=0)]
Angle = Annotated[float, Field(strict=True, allow_inf_nan=False, gt=0, lt=90)]
server = MCPServer(
    "nprdda-pre",
    version="0.1.0",
    instructions="在 Windows NPR-DDA S.2D-Pre V1.1 中操作二维坡面几何。"
    "draw_slope 使用 m 和 deg。revise_model 仅修改坡角并另存。"
    "只有 status=geometry_verified 表示已重新打开并通过原生坐标回读。",
)


@server.tool(structured_output=True)
async def draw_slope(
    height: Length,
    angle: Angle,
    platform_width: Length,
    length_unit: Literal["m"],
    angle_unit: Literal["deg"],
    output_name: str,
) -> dict[str, Any]:
    """按坡高、坡角和坡脚平台宽度创建可编辑坡面，另存并回读原生模型。"""
    try:
        slope = Slope(height, angle, platform_width, length_unit, angle_unit)
        return await asyncio.to_thread(Jobs().run, slope, output_name)
    except ValueError as error:
        raise ToolError(str(error)) from error


@server.tool(structured_output=True)
async def revise_model(
    model_id: str, angle: Angle, angle_unit: Literal["deg"], output_name: str
) -> dict[str, Any]:
    """使用已验证的任务 ID，新版本仅改坡角。父模型保留。"""
    try:
        return await asyncio.to_thread(Jobs().revise, model_id, angle, angle_unit, output_name)
    except ValueError as error:
        raise ToolError(str(error)) from error


@server.tool(structured_output=True)
async def get_job_status(job_id: str) -> dict[str, Any]:
    """返回本地任务当前步骤、错误详情、文件路径和回读状态。"""
    try:
        return await asyncio.to_thread(Jobs().get, job_id)
    except ValueError as error:
        raise ToolError(str(error)) from error


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("serve", help="启动 MCP stdio 服务")
    draw = sub.add_parser("draw")
    draw.add_argument("--height", type=float, required=True)
    draw.add_argument("--platform-width", type=float, required=True)
    draw.add_argument("--length-unit", choices=["m"], required=True)
    revise = sub.add_parser("revise")
    revise.add_argument("--model-id", required=True)
    for action in (draw, revise):
        action.add_argument("--angle", type=float, required=True)
        action.add_argument("--angle-unit", choices=["deg"], required=True)
        action.add_argument("--output-name", required=True)
    status = sub.add_parser("status")
    status.add_argument("--job-id", required=True)
    options = vars(parser.parse_args())
    command = options.pop("command")
    if command == "serve":
        await server.run_stdio_async()
        return 0
    actions = {"draw": draw_slope, "revise": revise_model, "status": get_job_status}
    try:
        result = await actions[command](**options)
    except ToolError as error:
        parser.exit(2, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result["status"] == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
