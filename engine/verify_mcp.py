"""End-to-end acceptance for the MCP protocol and the real Pre desktop."""
import argparse
import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from jobs import DEFAULT_ROOT, read_json, sha256, write_json


async def acceptance(root):
    root = root.resolve()
    server_path = Path(__file__).with_name("server.py").resolve()
    config = StdioServerParameters(
        command=sys.executable, args=[str(server_path), "serve"],
        env={"NPRDDA_JOB_ROOT": str(root), "PYTHONUTF8": "1"},
    )
    async with stdio_client(config) as (incoming, outgoing):
        async with ClientSession(incoming, outgoing, read_timeout_seconds=120) as client:
            init = await client.initialize()
            schemas = await client.list_tools()
            names = sorted(tool.name for tool in schemas.tools)
            assert names == ["draw_slope", "get_job_status", "revise_model"], names

            async def call(name, arguments):
                result = await client.call_tool(name, arguments)
                if result.is_error or result.structured_content is None:
                    raise RuntimeError(str(result.content))
                return result.structured_content

            args = {
                "height": 12, "angle": 55, "platform_width": 4,
                "length_unit": "m", "angle_unit": "deg", "output_name": "rock-slope-A-55deg",
            }
            invalid = await client.call_tool("draw_slope", args | {"angle": 90})
            missing = await client.call_tool(
                "draw_slope", {key: val for key, val in args.items() if key != "height"}
            )
            assert invalid.is_error and missing.is_error
            print("MCP 已列出 3 个工具。90° 与缺失坡高均被拒绝。", flush=True)
            a = await call("draw_slope", args)
            print(f"A {a['job_id']} {a['status']} {a['step']} {a['error']}", flush=True)
            assert a["status"] == "geometry_verified", a
            source = Path(a["files"]["model"])
            old_hash = sha256(source)
            revise_args = {"model_id": a["job_id"], "angle": 50, "angle_unit": "deg"}
            b = await call("revise_model", revise_args | {"output_name": "rock-slope-B-50deg"})
            print(f"B {b['job_id']} {b['status']} {b['step']} {b['error']}", flush=True)
            assert b["status"] == "geometry_verified", b
            assert b["parent_model_id"] == a["job_id"] and sha256(source) == old_hash
            assert b["parameters"] == (a["parameters"] | {"angle": 50})
            duplicate = await call("revise_model", revise_args | {"output_name": args["output_name"]})
            print(f"same name {duplicate['job_id']} {duplicate['status']}", flush=True)
            copy = Path(duplicate["files"]["model"])
            assert duplicate["status"] == "geometry_verified", duplicate
            assert copy.name == source.name and copy.parent != source.parent
            assert sha256(source) == old_hash
            verified = []
            for record in (a, b, duplicate):
                status = await call("get_job_status", {"job_id": record["job_id"]})
                assert status == record
                assert record["write_pid"] != record["readback_pid"]
                evidence = read_json(Path(status["files"]["verification"]))
                assert evidence["segments"] == 2 and evidence["adjacency"] == [[0, 1], [1, 2]]
                assert evidence["measured"]["height_m"] == 12
                assert evidence["measured"]["platform_width_m"] == 4
                assert abs(evidence["error"]["angle_deg"]) <= 0.005
                verified.append({
                    "job_id": record["job_id"], "files": record["files"],
                    "measured": evidence["measured"], "displayed_rows": evidence["displayed_rows"],
                })
            report = {
                "server": init.server_info.name,
                "protocol_version": init.protocol_version,
                "tools": names,
                "invalid_angle_rejected": True,
                "height_missing_rejected": True,
                "duplicate_filename_kept_separate": True,
                "parent_sha256_unchanged": old_hash,
                "A": verified[0], "B": verified[1], "duplicate_name_check": verified[2],
            }
            target = root / "mcp-acceptance.json"
            write_json(target, report)
            print(target, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    asyncio.run(acceptance(parser.parse_args().root))
