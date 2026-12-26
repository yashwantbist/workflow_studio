"""Local MCP server. Only opted-in workflows can be seen or executed."""

import os
from typing import Literal, Any
import httpx
from mcp.server.fastmcp import FastMCP
from memory import HOME

mcp = FastMCP("Workflow Studio")
base = f"http://127.0.0.1:{int(os.getenv('STUDIO_PORT', '8765'))}/bridge"


async def request(method, path, key="", data=None):
    if key and not (key.isalnum() and len(key) <= 64):
        raise ValueError("Invalid identifier")
    token = (HOME / "connector.key").read_text().strip()
    async with httpx.AsyncClient(trust_env=False, timeout=10) as client:
        result = await client.request(
            method,
            base + path + key,
            json=data,
            headers={"Authorization": "Bearer " + token},
        )
    if result.is_error:
        raise ValueError(result.json().get("detail", "Studio rejected this operation"))
    return result.json()


@mcp.tool()
async def list_workflows() -> list[dict[str, Any]]:
    """List only workflows locally enabled for unattended execution and their schedules."""
    return await request("GET", "/list")


@mcp.tool()
async def run_workflow(workflow_id: str) -> dict[str, Any]:
    """Queue one approved workflow. This performs real browser or native desktop input and records a video. Returns a run id."""
    return await request("POST", "/run/", workflow_id)


@mcp.tool()
async def get_run(run_id: str) -> dict[str, Any]:
    """Get progress and local video link for an enabled workflow run."""
    return await request("GET", "/status/", run_id)


@mcp.tool()
async def schedule_workflow(
    workflow_id: str,
    frequency: Literal["daily", "weekdays", "hourly"],
    time: str,
    zone: str = "America/Toronto",
) -> dict[str, Any]:
    """Create or replace one recurring schedule. Local HH:MM, IANA timezone. Hourly uses MM."""
    return await request(
        "POST",
        "/schedule/",
        workflow_id,
        dict(frequency=frequency, time=time, zone=zone),
    )


@mcp.tool()
async def remove_schedule(workflow_id: str) -> str:
    """Remove the recurring schedule for one enabled workflow."""
    await request("POST", "/schedule/", workflow_id)
    return "Schedule removed"


if __name__ == "__main__":
    mcp.run(transport="stdio")
