"""Single-operator loopback UI, worker, scheduler and restricted MCP bridge."""

import asyncio
import json
import os
import re
import secrets
import shutil
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from urllib.parse import parse_qs
from uuid import uuid4
from zoneinfo import ZoneInfoNotFoundError

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import autolearn
import memory as db
import schedule_mcp
import task_agent
from engine import Capture, PRACTICE, origin, replay
from desktop import DesktopCapture, replay_desktop
from memory import ROOT, HOME, MEDIA, now

PORT = int(os.getenv("STUDIO_PORT", "8765"))
BASE = f"http://127.0.0.1:{PORT}"
KEY = HOME / "connector.key"
capture = None
last_capture = {}
queue = asyncio.Queue()
active = {}
plans = task_agent.Plans()
bundles = {}
jobs = set()
last_mcp = None


def require(ok, reason, code=409):
    if not ok:
        raise HTTPException(code, reason)


def flow_for(key):
    flow = db.get("flow", key)
    require(flow, "Workflow not found", 404)
    return flow


def idle(key):
    require(key not in active, "Wait for this run to finish.")


def disable(flow):
    flow["auto"] = False
    flow["access_version"] = uuid4().hex
    flow.pop("schedule", None)


def schedule(flow, spec):
    require(flow["auto"], "Enable unattended runs in Studio first.")
    if spec:
        try:
            spec["next"] = db.next_time(spec)
        except (ValueError, ZoneInfoNotFoundError):
            raise HTTPException(422, "Check your time and time zone.")
        flow["schedule"] = spec
    else:
        flow.pop("schedule", None)
    db.put("flow", flow)
    return flow.get("schedule")


def desktop_busy():
    return any(flow_for(k)["kind"] == "desktop" for k in active)


def enqueue(flow, source, assist=False, correct=0):
    require(not bundles, "Wait for the agent plan to finish.")
    if flow["kind"] == "desktop":
        require(
            not active and not capture,
            "Finish the current recording or run before controlling the desktop.",
        )
    require(flow["approved"] and flow["steps"], "Review this workflow first.")
    require(source == "Manual" or flow["auto"], "Unattended access is off.")
    idle(flow["id"])
    run = dict(
        id=uuid4().hex,
        flow=flow["id"],
        name=flow["name"],
        source=source,
        created=now(),
        status="Queued",
        step=0,
        total=len(flow["steps"]),
    )
    if flow["kind"] == "desktop":
        run["assist"] = bool(assist and source == "Manual")
        if correct:
            require(
                run["assist"]
                and 1 <= correct <= len(flow["steps"])
                and flow["steps"][correct - 1]["action"] in ("left", "right", "double"),
                "Choose a click step with adaptive assistance enabled.",
                422,
            )
            run["correct"] = correct
    db.put("run", run)
    stop = asyncio.Event()
    active[flow["id"]] = stop
    queue.put_nowait((flow, run, stop))
    return run


async def worker():
    while True:
        flow, run, stop = await queue.get()
        retired = []
        managed = bool(run.get("agent"))
        if managed and stop.is_set():
            run.update(
                status="Skipped",
                finished=now(),
                error="The plan stopped before this workflow.",
            )
            db.put("run", run)
            end_member(run, stop)
            queue.task_done()
            continue

        def progress(index, video=None):
            if video:
                run["video"] = video
            else:
                run["step"] = index
            db.put("run", run)

        try:
            if stop.is_set():
                raise InterruptedError()
            run["status"] = "Running"
            db.put("run", run)
            if flow["kind"] == "desktop":
                retired = await asyncio.wait_for(
                    replay_desktop(flow, progress, stop, run), timeout=600
                )
            else:
                await asyncio.wait_for(replay(flow, progress, stop), timeout=600)
            run["status"] = "Completed"
        except InterruptedError:
            run["status"] = "Stopped"
        except Exception as exc:
            run["status"] = "Failed"
            run["error"] = (
                str(exc)
                if isinstance(exc, ValueError)
                else (
                    "Desktop run failed. Check native permissions, the target window and the time limit."
                    if flow["kind"] == "desktop"
                    else "Check Chromium installation and network."
                    if not run["step"]
                    else "The expected control was unavailable or timed out. Review the video."
                )
            )
        finally:
            if run["status"] in {"Queued", "Running"}:
                run["status"] = "Interrupted"
            current = flow_for(flow["id"])
            if run["status"] == "Completed":
                if run.get("learned"):
                    # Persist only visual alternatives, never temporary plan text.
                    for saved, executed in zip(current["steps"], flow["steps"]):
                        if "variants" in executed:
                            saved["variants"] = executed["variants"]
                if not run.get("temporary"):
                    current["tested"] = not run.get("assisted", False)
                if run.get("assisted"):
                    current["tested"] = False
                    disable(current)
                    run.setdefault("trace", []).append(
                        dict(
                            step=run["step"],
                            at=now(),
                            message="Run again without assistance before enabling schedules or MCP",
                        )
                    )
            else:
                current["tested"] = False
                disable(current)
            db.put("flow", current)
            run["finished"] = now()
            db.put("run", run)
            if managed:
                end_member(run, stop)
            else:
                active.pop(flow["id"], None)
            queue.task_done()
            if retired:
                from vision import discard

                for variant in retired:
                    try:
                        discard(variant)
                    except OSError:
                        pass


def tick():
    for f in db.all_items("flow"):
        spec = f.get("schedule")
        if not f["auto"] or not spec or spec["next"] > now():
            continue
        late = (
            datetime.now(timezone.utc) - datetime.fromisoformat(spec["next"])
        ).total_seconds()
        schedule(f, spec)
        if (
            not bundles
            and late < 60
            and f["id"] not in active
            and not (f["kind"] == "desktop" and (active or capture))
        ):
            enqueue(f, "Schedule")


async def timer():
    while True:
        tick()
        await asyncio.sleep(5)


@asynccontextmanager
async def lifespan(app):
    global queue, capture, last_capture
    queue = asyncio.Queue()
    active.clear()
    bundles.clear()
    plans.cache.clear()
    capture, last_capture = None, {}
    db.init()
    autolearn.initialize()
    if not KEY.exists():
        with open(KEY, "x", encoding="utf8") as out:
            out.write(secrets.token_urlsafe(36))
        KEY.chmod(0o600)
    if not db.get("meta", "initialized"):
        sample = json.loads((ROOT / "sample.json").read_text(encoding="utf8"))
        sample["created"] = now()
        shutil.copyfile(ROOT / "sample.webm", MEDIA / "sample.webm")
        db.put("flow", sample)
        db.put("meta", {"id": "initialized"})
    for r in db.all_items("run"):
        if r["status"] in {"Running", "Queued"}:
            r["status"] = "Interrupted"
            db.put("run", r)
            f = db.get("flow", r["flow"])
            if f:
                disable(f)
                f["tested"] = False
                db.put("flow", f)
    auth = schedule_mcp.LocalOAuth(BASE)
    server = schedule_mcp.build_server(auth, update_schedule)
    app.state.oauth = auth
    app.state.mcp = server.streamable_http_app()
    app.state.mcp_paths = {route.path for route in app.state.mcp.routes}
    tasks = [asyncio.create_task(worker()), asyncio.create_task(timer())]
    try:
        async with server.session_manager.run():
            yield
    finally:
        await autolearn.shutdown()
        if capture:
            capture.stop.set()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, *list(jobs), return_exceptions=True)


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


class ScheduleRoutes:
    """Dispatch SDK routes behind the same loopback checks as the Studio UI."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"] in app.state.mcp_paths:
            return await app.state.mcp(scope, receive, send)
        await self.app(scope, receive, send)


app.add_middleware(ScheduleRoutes)


@app.middleware("http")
async def local_only(request: Request, call_next):
    global last_mcp
    h = request.headers
    path = request.url.path
    navigation = (path in {"/authorize", "/connect.html"} and request.method == "GET"
                  and h.get("sec-fetch-mode") == "navigate")
    if (
        h.get("host") != f"127.0.0.1:{PORT}"
        or h.get("origin", BASE) != BASE
        or (not navigation and h.get("sec-fetch-site", "none") not in {"same-origin", "none"})
    ):
        return JSONResponse({"detail": "Use " + BASE}, 403)
    if request.url.path.startswith("/bridge"):
        if not secrets.compare_digest(
            h.get("authorization", ""), "Bearer " + KEY.read_text().strip()
        ):
            return JSONResponse({"detail": "Invalid connector key"}, 403)
        last_mcp = now()
    elif path in app.state.mcp_paths:
        # The SDK validates PKCE and redirects. Reject conflicting token audiences too.
        if path == "/token" and request.method == "POST":
            if h.get("content-type", "").split(";")[0] != "application/x-www-form-urlencoded":
                return JSONResponse({"error": "invalid_request"}, 400)
            fields = parse_qs((await request.body()).decode(errors="replace"), keep_blank_values=True)
            if "resource" in fields and fields["resource"] != [app.state.oauth.resource]:
                return JSONResponse({"error": "invalid_target"}, 400)
    elif request.method != "GET" and h.get("x-studio") != "local":
        return JSONResponse({"detail": "Studio header required"}, 403)
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; media-src 'self' blob:; "
        "style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/connections/review")
async def review_connection(ticket: str):
    return app.state.oauth.review(ticket)


@app.post("/api/connections/decide")
async def decide_connection(data: schedule_mcp.Decision):
    return app.state.oauth.decide(data)


@app.delete("/api/connections/{client_id}")
async def disconnect(client_id: str):
    app.state.oauth.disconnect(client_id)
    return {"disconnected": True}


@app.get("/api/state")
async def state():
    config = {"command": sys.executable, "args": [str(ROOT / "connector.py")]}
    if os.getenv("STUDIO_HOME") or PORT != 8765:
        config["env"] = {"STUDIO_HOME": str(HOME), "STUDIO_PORT": str(PORT)}
    return {
        "model_available": bool(task_agent.MODEL),
        "flows": db.all_items("flow"),
        "runs": db.all_items("run"),
        "capture": (
            {
                "name": capture.name,
                "kind": getattr(capture, "kind", "browser"),
                "status": capture.status,
                "count": len(capture.events),
            }
            if capture
            else None
        ),
        "result": last_capture,
        "last_mcp": last_mcp,
        "connections": app.state.oauth.connections(),
        "schedule_url": app.state.oauth.resource,
        "config": {"mcpServers": {"workflow-studio": config}},
    }


class Goal(BaseModel):
    prompt: str = Field(min_length=1, max_length=800)
    choices: dict[str, str] = {}
    fields: dict[str, int] = {}
    model: bool = False


class Approval(BaseModel):
    token: str = Field(min_length=32, max_length=32)
    approve: bool = False
    remember: bool = False
    assist: bool = True


@app.post("/api/agent/plan")
async def make_plan(data: Goal):
    try:
        return await plans.build(
            data.prompt, db.all_items("flow"), data.choices, data.fields, data.model
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/agent/start")
async def start_plan(data: Approval):
    require(data.approve, "Review and approve the whole plan first.", 403)
    require(
        not active and not capture and not bundles,
        "Finish the active run or recording first.",
    )
    try:
        items = plans.consume(data.token, lambda key: db.get("flow", key))
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    group = uuid4().hex
    stop = asyncio.Event()
    runs = []
    for i, (f, item) in enumerate(items):
        run = dict(
            id=uuid4().hex,
            flow=f["id"],
            name=f["name"],
            source="Manual",
            created=now(),
            status="Queued",
            step=0,
            total=len(f["steps"]),
            agent=group,
            position=i + 1,
            count=len(items),
            temporary=bool(item["overrides"]),
            assist=bool(data.assist and f["kind"] == "desktop"),
        )
        runs.append(run)
    db.put_many("run", runs)
    bundles[group] = {"items": items, "remember": data.remember, "stop": stop}
    for (f, _), run in zip(items, runs):
        active[f["id"]] = stop
        queue.put_nowait((f, run, stop))
    return {"id": group, "runs": [r["id"] for r in runs]}


def end_member(run, stop):
    group = run["agent"]
    if run["status"] != "Completed":
        stop.set()
    if run["position"] != run["count"]:
        return
    bundle = bundles.pop(group)
    updated = []
    for f, item in bundle["items"]:
        active.pop(f["id"], None)
        if bundle["remember"] and not stop.is_set():
            current = flow_for(f["id"])
            wording = current.get("phrases", [])
            for phrase in item["goals"]:
                wording = [phrase] + [
                    p for p in wording if p.casefold() != phrase.casefold()
                ]
            current["phrases"] = wording[:12]
            updated.append(current)
    if updated:
        db.put_many("flow", updated)


@app.delete("/api/agent/phrases/{key}")
async def clear_phrases(key: str):
    idle(key)
    f = flow_for(key)
    f.pop("phrases", None)
    db.put("flow", f)
    return {"removed": True}


class New(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    url: str = Field(default=PRACTICE, max_length=2048)
    desktop: bool = False
    recording_consent: bool = False


async def record(session):
    global capture, last_capture
    try:
        flow = await session.run()
        if flow:
            db.put("flow", flow)
            last_capture = {"flow": flow["id"]}
    except Exception as exc:
        print("Recording error:", type(exc).__name__)
        last_capture = {
            "error": (
                str(exc)
                if isinstance(exc, ValueError)
                else "Desktop recording failed. Check permissions and dependencies."
            )
            if isinstance(session, DesktopCapture)
            else "Cannot record this page. Check Chromium, the URL and same-site navigation."
        }
    finally:
        capture = None


@app.post("/api/record")
async def start(data: New):
    global capture, last_capture
    require(
        not bundles
        and not capture
        and not desktop_busy()
        and not (data.desktop and active),
        "Finish the current recording or desktop run first.",
    )
    try:
        origin(data.url)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    require(data.name.strip(), "Enter a name", 422)
    require(
        not data.desktop or data.recording_consent,
        "Confirm screen recording first.",
        403,
    )
    capture = (
        DesktopCapture(data.name.strip())
        if data.desktop
        else Capture(data.name.strip(), data.url)
    )
    last_capture = {}
    job = asyncio.create_task(record(capture))
    jobs.add(job)
    job.add_done_callback(jobs.discard)
    return {"started": True}


@app.post("/api/stop")
async def stop_capture(discard: bool = False):
    require(capture, "No active recording")
    capture.cancel = discard
    capture.stop.set()
    return {"stopping": True}


@app.post("/api/clip")
async def clip(request: Request, name: str, analyze: bool = True):
    require(0 < len(name.strip()) <= 80, "Enter a name", 422)
    fmt = request.headers.get("content-type", "").split(";")[0]
    require(fmt in {"video/webm", "video/mp4"}, "Unsupported video format", 422)
    key = uuid4().hex
    file = MEDIA / (key + (".mp4" if fmt.endswith("mp4") else ".webm"))
    try:
        with file.open("xb") as out:
            async for chunk in request.stream():
                require(
                    out.tell() + len(chunk) <= 300 * 1024**2,
                    "Video exceeds 300 MB",
                    413,
                )
                out.write(chunk)
        with file.open("rb") as src:
            header = src.read(16)
        require(
            header.startswith(bytes.fromhex("1a45dfa3"))
            if fmt.endswith("webm")
            else header[4:8] == b"ftyp",
            "Video could not be read",
            422,
        )
        markers = json.loads(request.headers.get("x-markers", "[]"))
        steps = [
            {"ms": int(t), "label": "Scene " + str(i + 1), "kind": "scene"}
            for i, t in enumerate(markers[:100])
        ]
        db.put(
            "flow",
            dict(
                id=key,
                name=name.strip(),
                kind="clip",
                video=file.name,
                created=now(),
                approved=False,
                auto=False,
                tested=False,
                steps=steps,
            ),
        )
        if analyze and "x-markers" not in request.headers:
            autolearn.start(key)
        return flow_for(key)
    except BaseException:
        file.unlink(missing_ok=True)
        raise


@app.post("/api/analyze/{key}")
async def analyze_clip(key: str):
    f = flow_for(key)
    require(f["kind"] == "clip", "Choose a screen recording.", 422)
    require(
        not db.get("flow", f.get("analysis", {}).get("draft", "")),
        "This clip already has a draft.",
    )
    autolearn.start(key)
    return flow_for(key)


@app.post("/api/analyze/{key}/cancel")
async def cancel_analysis(key: str):
    await autolearn.stop(key)
    return flow_for(key)


@app.post("/api/match/{key}")
async def match(key: str, consent: bool = False):
    f = flow_for(key)
    require(
        f.get("source_clip") and consent, "Confirm a one-time screen comparison.", 403
    )
    require(
        not desktop_busy() and not capture, "Finish your active desktop task first."
    )
    try:
        return await asyncio.to_thread(autolearn.match_open, f["steps"])
    except Exception as exc:
        raise HTTPException(
            409,
            "Cannot compare the desktop. Check screen access or choose the app from the list.",
        ) from exc


class Review(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    keep: list[int]
    values: dict[str, str] = {}
    keys: dict[str, list[str]] = {}
    desktop_consent: bool = False
    scopes: dict[str, dict[str, str]] = {}
    actions: dict[str, str] = {}
    expected: dict[str, str] = {}


@app.post("/api/review/{key}")
async def review(key: str, data: Review):
    f = flow_for(key)
    idle(key)
    require(
        f["kind"] in ("browser", "desktop")
        and data.name.strip()
        and data.keep
        and data.keep == sorted(set(data.keep))
        and min(data.keep) >= 0
        and max(data.keep) < len(f["steps"]),
        "Keep at least one valid step.",
        422,
    )
    if f["kind"] == "desktop":
        require(
            data.desktop_consent,
            "Confirm each desktop target before enabling real input.",
        )
    available = await native_windows() if f.get("source_clip") else []
    if f.get("source_clip"):
        idle(key)
        require(f == flow_for(key), "This workflow changed. Reopen the review.")
    steps = []
    stale = []
    for i in data.keep:
        step = f["steps"][i]
        if step["kind"] == "fill":
            value = data.values.get(str(i), "")
            require(
                0 < len(value) <= 500,
                "Supply a non-sensitive value for each text field.",
                422,
            )
            step["value"] = value
        if step["kind"] == "desktop":
            original = (
                step.get("scope"),
                step["action"],
                step.get("value", ""),
                step.get("keys", []),
            )
            require(not step["issue"], step["issue"], 422)
            if step.get("detected"):
                scope = data.scopes.get(str(i), {})
                require(
                    scope in available,
                    "Match each retained action to an open app window.",
                    422,
                )
                step["scope"] = scope
                action = data.actions.get(str(i), step["action"])
                require(
                    action in ("left", "right", "double"),
                    "Unsupported pointer action.",
                    422,
                )
                step["action"] = action
            value = data.values.get(str(i), "")
            keys = data.keys.get(str(i), [])
            require(
                len(value) <= 250 and all(c.isprintable() for c in value),
                "Use a single line of up to 250 printable characters.",
                422,
            )
            require(
                not step.get("needs_text") or value or step.get("detected"),
                "Supply the text for each F8 marker.",
                422,
            )
            require(
                len(keys) <= 8
                and all(
                    k
                    in (
                        "tab",
                        "enter",
                        "space",
                        "home",
                        "end",
                        "up",
                        "down",
                        "left",
                        "right",
                    )
                    for k in keys
                ),
                "Use only supported keys.",
                422,
            )
            require(
                step["action"] in ("left", "double") or (not value and not keys),
                "Attach keyboard input to a left click.",
                422,
            )
            if original != (step.get("scope"), step["action"], value, keys):
                stale.extend(step.pop("variants", []))
            expected = data.expected.get(str(i), step.get("expected", "")).strip()
            require(
                len(expected) <= 100 and expected.isprintable() if expected else True,
                "Use up to 100 printable characters for a screen check.",
                422,
            )
            step.update(value=value, keys=keys, expected=expected)
            if step.get("detected"):
                step["needs_text"] = bool(value)
        steps.append(step)
    removed = [
        s
        for j, s in enumerate(f["steps"])
        if j not in data.keep and s["kind"] == "desktop"
    ]
    disable(f)
    f.pop("phrases", None)
    f.update(steps=steps, approved=True, tested=False, name=data.name.strip())
    db.put("flow", f)
    removed.extend(stale)
    if removed:
        from vision import discard

        for step in removed:
            discard(step)
    return f


@app.get("/api/target/{asset}")
async def target_image(asset: str):
    require(re.fullmatch(r"[0-9a-f]{32}", asset), "Unknown target.", 404)
    path = HOME / "targets" / (asset + ".png")
    require(path.is_file(), "Unknown target.", 404)
    return FileResponse(path, media_type="image/png")


@app.post("/api/run/{key}")
async def run(key: str, assist: bool = False, correct: int = 0):
    return enqueue(flow_for(key), "Manual", assist, correct)


@app.delete("/api/memory/{key}/{asset}")
async def forget_variant(key: str, asset: str):
    from vision import discard

    idle(key)
    f = flow_for(key)
    require(f["kind"] == "desktop", "Desktop workflow required.", 422)
    for step in f["steps"]:
        for v in step.get("variants", []):
            if v["asset"] == asset:
                step["variants"].remove(v)
                disable(f)
                f["tested"] = False
                db.put("flow", f)
                discard(v)
                return {"removed": True}
    raise HTTPException(404, "Correction unavailable.")


@app.post("/api/cancel/{key}")
async def cancel(key: str):
    require(key in active, "Run already finished")
    active[key].set()
    return {"stopping": True}


@app.post("/api/access/{key}")
async def access(key: str, enabled: bool):
    f = flow_for(key)
    if enabled:
        idle(key)
        require(f["tested"] and f["approved"], "Complete a manual test first.")
        if not f["auto"]:
            f["access_version"] = uuid4().hex
        f["auto"] = True
    else:
        disable(f)
        if key in active:
            active[key].set()
    return db.put("flow", f)


class Spec(BaseModel):
    frequency: str
    time: str = Field(pattern=r"^\d\d:\d\d$")
    zone: str = Field(max_length=80)


@app.post("/api/schedule/{key}")
@app.post("/bridge/schedule/{key}")
async def set_schedule(key: str, spec: Spec | None = None):
    return update_schedule(key, spec.model_dump() if spec else None)


def update_schedule(key, spec):
    idle(key)
    return schedule(flow_for(key), spec)


@app.delete("/api/run/{key}")
async def delete_run(key: str):
    run = db.get("run", key)
    require(run, "Run not found", 404)
    require(run["status"] not in {"Queued", "Running"}, "Wait for the run to finish.")
    if run.get("video"):
        (MEDIA / run["video"]).unlink(missing_ok=True)
    db.remove(key)
    return {"deleted": True}


@app.delete("/api/flow/{key}")
async def delete(key: str):
    f = flow_for(key)
    idle(key)
    if f["kind"] == "clip":
        await autolearn.stop(key)
    if f.get("source_clip"):
        source = db.get("flow", f["source_clip"])
        if source and source.get("analysis", {}).get("draft") == key:
            source.pop("analysis", None)
            db.put("flow", source)
    if f["kind"] == "desktop":
        from vision import discard

        for step in f["steps"]:
            discard(step)
    for item in [r for r in db.all_items("run") if r["flow"] == key] + [f]:
        if item.get("video"):
            (MEDIA / item["video"]).unlink(missing_ok=True)
        db.remove(item["id"])
    return {"deleted": True}


@app.get("/media/{file}")
async def media(file: str):
    require(
        re.fullmatch(r"[a-zA-Z0-9@_-]+\.(webm|mp4)", file) and (MEDIA / file).is_file(),
        "Video unavailable",
        404,
    )
    return FileResponse(MEDIA / file, media_type="video/" + file.split(".")[-1])


@app.get("/bridge/list")
async def available():
    return [
        {
            "id": f["id"],
            "name": f["name"],
            "steps": len(f["steps"]),
            "kind": f["kind"],
            "schedule": f.get("schedule"),
        }
        for f in db.all_items("flow")
        if f["auto"]
    ]


@app.post("/bridge/run/{key}")
async def bridge_run(key: str):
    return enqueue(flow_for(key), "MCP")


@app.get("/bridge/status/{key}")
async def status(key: str):
    run = db.get("run", key)
    require(run and flow_for(run["flow"])["auto"], "Run unavailable", 404)
    if run.get("video"):
        run["video"] = BASE + "/media/" + run["video"]
    return run


@app.post("/api/practice")
async def practice():
    require(
        not capture and not desktop_busy(), "Finish the active desktop session first."
    )
    proc = await asyncio.create_subprocess_exec(
        sys.executable, str(ROOT / "practice_desktop.py")
    )
    asyncio.create_task(proc.wait())
    return {"opened": True}


def list_windows():
    try:
        from windowscope import Windows, valid

        windows = Windows().all()
        return [
            w.scope
            for w in windows
            if valid(w)
            and "AI Workflow Studio" not in w.title
            and w.rect[2] > 80
            and w.rect[3] > 40
            and sum(v.scope == w.scope for v in windows) == 1
        ][:100]
    except Exception as exc:
        raise HTTPException(
            409, "Cannot read desktop windows. Check OS permissions and display."
        ) from exc


@app.post("/api/windows")
async def native_windows():
    return await asyncio.to_thread(list_windows)


class Mark(BaseModel):
    scope: dict[str, str]
    ms: int = Field(ge=0)
    x: int = Field(ge=0, lt=500)
    y: int = Field(ge=0, lt=270)
    image: str = Field(max_length=600000)
    action: str = Field(pattern="^(left|double|right)$")


class Marked(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    marks: list[Mark] = Field(min_length=1, max_length=40)


def extract_mark(mark):
    import base64, cv2, numpy as np
    from vision import learn_target

    raw = base64.b64decode(mark.image, validate=True)
    if (
        not raw.startswith(bytes.fromhex("89504e470d0a1a0a"))
        or int.from_bytes(raw[16:20], "big") > 500
        or int.from_bytes(raw[20:24], "big") > 270
    ):
        raise ValueError("Invalid frame")
    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("Unreadable frame")
    return dict(
        kind="desktop",
        scope=mark.scope,
        ms=mark.ms,
        keys=[],
        label=mark.scope["title"],
        action=mark.action,
        **learn_target(img, mark.x, mark.y),
    )


@app.post("/api/learn/{key}")
async def learn_clip(key: str, data: Marked):
    import vision

    f = flow_for(key)
    require(
        f["kind"] == "clip" and data.name.strip(),
        "Select a screen guide and a workflow name.",
        422,
    )
    available = await native_windows()
    require(
        all(m.scope in available for m in data.marks),
        "Reopen the selected windows before training.",
        422,
    )
    video = uuid4().hex + os.path.splitext(f["video"])[1]
    steps = []
    try:
        for mark in sorted(data.marks, key=lambda mark: mark.ms):
            step = await asyncio.to_thread(extract_mark, mark)
            steps.append(step)
            require(not step["issue"], step["issue"], 422)
        try:
            os.link(MEDIA / f["video"], MEDIA / video)
        except OSError:
            shutil.copyfile(MEDIA / f["video"], MEDIA / video)
        return db.put(
            "flow",
            dict(
                id=uuid4().hex,
                name=data.name.strip(),
                created=now(),
                kind="desktop",
                approved=False,
                tested=False,
                auto=False,
                video=video,
                steps=steps,
            ),
        )
    except Exception as exc:
        for s in steps:
            vision.discard(s)
        (MEDIA / video).unlink(missing_ok=True)
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(
            422,
            "Could not learn a target. Select a clear control away from the frame edge.",
        ) from exc


app.mount("/", StaticFiles(directory=ROOT / "web", html=True), name="web")
if __name__ == "__main__":
    print("Open", BASE, flush=True)
    uvicorn.run(app, host="127.0.0.1", port=PORT, access_log=False)
