"""Launch disposable Studio, use the browser UI and call the five tools over real MCP stdio."""

import json
import asyncio
import os
import sys
import tempfile
import subprocess
import socket
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from mcp.client.auth import OAuthClientProvider
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import OAuthClientMetadata
import httpx
from playwright.async_api import async_playwright
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

root = Path(__file__).resolve().parents[1]


class SessionStorage:
    tokens = client = None

    async def get_tokens(self):
        return self.tokens

    async def set_tokens(self, tokens):
        self.tokens = tokens

    async def get_client_info(self):
        return self.client

    async def set_client_info(self, client_info):
        self.client = client_info


async def oauth_check(base, browser, page):
    """The MCP SDK initiates OAuth. Playwright acts as the local operator."""
    callback = "http://127.0.0.1:45505/callback"
    consent = await browser.new_page()
    consent.set_default_timeout(8000)
    await consent.route(callback + "*", lambda route: route.fulfill(body="Connected"))

    async def open_browser(url):
        await consent.goto(url)

    async def finish():
        await consent.get_by_text("Schedule test client").wait_for()
        assert await consent.locator("#allow").is_disabled()
        await consent.get_by_role("checkbox", name="Weekly sales report", exact=False).check()
        await consent.locator("#allow").click()
        await consent.wait_for_url(callback + "*")
        result = parse_qs(urlsplit(consent.url).query)
        return result["code"][0], result["state"][0]

    address = base + "/mcp"
    store = SessionStorage()
    auth = OAuthClientProvider(
        server_url=address,
        client_metadata=OAuthClientMetadata(
            client_name="Schedule test client", redirect_uris=[callback],
            token_endpoint_auth_method="none",
        ),
        storage=store, redirect_handler=open_browser, callback_handler=finish,
    )
    async with httpx.AsyncClient(auth=auth, trust_env=False, follow_redirects=True) as http:
        async with streamable_http_client(address, http_client=http) as (reader, writer, _):
            async with ClientSession(reader, writer) as client:
                await client.initialize()
                assert len((await client.list_tools()).tools) == 3
                result = await client.call_tool("schedule_workflow", {
                    "workflow_id": "sample", "frequency": "daily", "time": "07:10",
                    "zone": "America/Toronto",
                })
                assert not result.isError, result.content
                await page.get_by_text("Schedule test client", exact=True).wait_for()
                await page.get_by_text("Daily at 07:10", exact=False).first.wait_for()
                await page.get_by_role("button", name="Disconnect", exact=True).click()
                await page.locator("dialog").get_by_role("button", name="Disconnect", exact=True).click()
                await page.get_by_text("Schedule test client", exact=True).wait_for(state="detached")
    await consent.close()
    print("Browser consent, MCP OAuth, schedule update and disconnect passed", flush=True)


async def check(base):
    async with httpx.AsyncClient(base_url=base, trust_env=False) as http:
        for _ in range(60):
            try:
                if (await http.get("/api/state")).is_success:
                    break
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.2)
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                executable_path=os.getenv("STUDIO_CHROMIUM") or None
            )
            page = await browser.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.set_default_timeout(8000)
            await page.goto(base)

            async def click(name):
                await page.get_by_role("button", name=name, exact=True).first.click()

            await click("Schedule")
            await click("Allow unattended runs")
            await page.locator("#zone").fill("America/Toronto")
            await click("Save schedule")
            await page.locator("dialog").wait_for(state="hidden")
            await click("Schedules")
            await page.get_by_text("Weekly sales report").wait_for()
            await click("MCP connection")
            await oauth_check(base, browser, page)
            await page.get_by_text("Advanced · Local stdio connector").click()
            await page.locator("pre").wait_for()
            print("Browser scheduling passed", flush=True)
            cfg = (await http.get("/api/state")).json()["config"]["mcpServers"][
                "workflow-studio"
            ]
            params = StdioServerParameters(**cfg)
            async with stdio_client(params) as (reader, writer):
                async with ClientSession(reader, writer) as client:
                    await client.initialize()
                    assert len((await client.list_tools()).tools) == 5

                    async def tool(name, args):
                        result = await client.call_tool(name, args)
                        assert not result.isError, result.content
                        return result

                    workflows = await tool("list_workflows", {})
                    assert "Weekly sales report" in str(workflows.content)
                    key = {"workflow_id": "sample"}
                    await tool(
                        "schedule_workflow",
                        {**key, "frequency": "daily", "time": "06:30"},
                    )
                    await tool("remove_schedule", key)
                    run = json.loads((await tool("run_workflow", key)).content[0].text)
                    for _ in range(50):
                        status = json.loads(
                            (await tool("get_run", {"run_id": run["id"]}))
                            .content[0]
                            .text
                        )
                        if status["status"] not in ["Running", "Queued"]:
                            break
                        await asyncio.sleep(0.6)
                    assert status["status"] == "Completed", status
                    res = await http.get(status["video"])
                    assert (
                        res.content[:4] == bytes.fromhex("1a45dfa3")
                        and len(res.content) > 10000
                    )
                    print(
                        "MCP handshake, all five tools, real replay and video passed",
                        flush=True,
                    )
            await page.reload()
            await click("Run history")
            await click("Watch")
            await page.locator("dialog video").evaluate("v=>v.play()")
            await click("Close")
            await click("Delete")
            await click("Delete run")
            await page.get_by_text(
                "Completed workflow runs will appear here."
            ).wait_for()
            await click("Workflows")
            await click("New recording")
            await page.locator("[data-act=clip]").click()
            await page.locator("#name").fill("Synthetic clip")
            # Simulate the OS share picker only. Real MediaRecorder encoding, save and playback.
            await page.evaluate("""() => {
              navigator.mediaDevices.getDisplayMedia=async()=>{
                const c=document.createElement('canvas');c.width=320;c.height=180
                const ctx=c.getContext('2d')
                setInterval(()=>{ctx.fillStyle=Date.now()%2000<1000?'blue':'orange';ctx.fillRect(0,0,320,180)},100)
                return c.captureStream(12)
              }
            }""")
            await click("Choose screen")
            await page.get_by_text("Stop and save").wait_for()
            await asyncio.sleep(2)
            await click("Stop and save")
            await (
                page.locator(".clipgrid h3")
                .filter(has_text="Synthetic clip")
                .wait_for()
            )
            await click("Open")
            await page.locator("dialog video").evaluate("v=>v.play()")
            await click("Close")
            await click("Delete")
            await click("Delete permanently")
            await page.locator("dialog").wait_for(state="hidden")
            print(
                "Screen guide capture, upload, playback and deletion passed", flush=True
            )
            await click("New recording")
            await page.locator("[data-act=teach]").click()
            await page.locator("#name").fill("Empty recording")
            await click("Start recording")
            await page.get_by_text("Recording · Empty recording").wait_for()
            await click("Finish")
            await page.get_by_text(
                "No supported actions captured.", exact=False
            ).wait_for()
            assert not errors, errors
            print("Recorder start and finish passed", flush=True)
            await browser.close()


if __name__ == "__main__":
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with tempfile.TemporaryDirectory() as home:
        env = {
            **os.environ,
            "STUDIO_HOME": home,
            "STUDIO_PORT": str(port),
            "STUDIO_TEST_HEADLESS": "1",
        }
        proc = subprocess.Popen([sys.executable, str(root / "studio.py")], env=env)
        try:
            asyncio.run(check("http://127.0.0.1:" + str(port)))
        finally:
            proc.terminate()
            proc.wait(20)
