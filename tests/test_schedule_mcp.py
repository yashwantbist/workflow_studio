"""Exercise real SDK authorization, HTTP transport and scheduler with isolated storage."""

import base64
import hashlib
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

import memory
import studio

LOCAL = {"X-Studio": "local"}
MCP = studio.BASE + "/mcp"
CALLBACK = "http://127.0.0.1:40010/callback"
VERIFIER = "a" * 64
CHALLENGE = (
    base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest())
    .decode()
    .rstrip("=")
)


class ConnectionTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        path = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        media = path / "videos"
        media.mkdir()
        stack.enter_context(
            patch.multiple(memory, HOME=path, DB=path / "store.db", MEDIA=media)
        )
        stack.enter_context(
            patch.multiple(studio, HOME=path, KEY=path / "k", MEDIA=media)
        )
        stack.enter_context(patch.multiple(studio.autolearn, HOME=path, MEDIA=media))
        self.http = stack.enter_context(
            TestClient(studio.app, base_url=studio.BASE, follow_redirects=False)
        )
        self.access(True)
        self.registration = {
            "client_name": "Local assistant",
            "redirect_uris": [CALLBACK],
            "token_endpoint_auth_method": "none",
        }
        self.client_id = self.http.post("/register", json=self.registration).json()[
            "client_id"
        ]

    def access(self, enabled):
        response = self.http.post(
            "/api/access/sample", params={"enabled": enabled}, headers=LOCAL
        )
        self.assertEqual(response.status_code, 200)

    def begin(self, resource=MCP):
        response = self.http.get(
            "/authorize",
            params={
                "response_type": "code",
                "client_id": self.client_id,
                "redirect_uri": CALLBACK,
                "scope": "schedules",
                "state": "abc",
                "resource": resource,
                "code_challenge": CHALLENGE,
                "code_challenge_method": "S256",
            },
        )
        return urlsplit(response.headers["location"])

    def decide(self, ticket, allow=True, selection=("sample",)):
        return self.http.post(
            "/api/connections/decide",
            headers=LOCAL,
            json={
                "ticket": ticket,
                "allow": allow,
                "workflows": selection,
            },
        )

    def approve(self):
        ticket = self.begin().fragment
        response = self.decide(ticket)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.decide(ticket).status_code, 410)
        result = parse_qs(urlsplit(response.json()["redirect"]).query)
        self.assertEqual(result["state"], ["abc"])
        return {
            "client_id": self.client_id,
            "grant_type": "authorization_code",
            "code": result["code"][0],
            "code_verifier": VERIFIER,
            "redirect_uri": CALLBACK,
            "resource": MCP,
        }

    def rpc(self, token, method, params=None):
        return self.http.post(
            "/mcp",
            headers={
                "Authorization": "Bearer " + token,
                "Accept": "application/json, text/event-stream",
            },
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
        )

    def test_native_client_with_web_fallbacks(self):
        local = "http://127.0.0.1:33418/"
        registration = {
            **self.registration,
            "redirect_uris": [
                "https://insiders.vscode.dev/redirect",
                "https://vscode.dev/redirect",
                "http://127.0.0.1/",
                local,
            ],
        }
        response = self.http.post("/register", json=registration)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["redirect_uris"], [local])
        params = {
            "response_type": "code",
            "client_id": response.json()["client_id"],
            "resource": MCP,
            "code_challenge": CHALLENGE,
            "code_challenge_method": "S256",
        }
        rejected = self.http.get(
            "/authorize",
            params={**params, "redirect_uri": "https://vscode.dev/redirect"},
        )
        self.assertEqual(rejected.status_code, 400)
        accepted = self.http.get("/authorize", params={**params, "redirect_uri": local})
        self.assertTrue(
            accepted.headers["location"].startswith(studio.BASE + "/connect.html#")
        )

    def test_discovery_consent_and_origin(self):
        challenge = self.http.post("/mcp")
        self.assertEqual(challenge.status_code, 401)
        self.assertIn(
            "/.well-known/oauth-protected-resource/mcp",
            challenge.headers["www-authenticate"],
        )
        self.assertEqual(
            self.http.get("/.well-known/oauth-protected-resource/mcp").json()[
                "resource"
            ],
            MCP,
        )
        self.assertEqual(
            self.http.post(
                "/register",
                headers={"Origin": "https://bad.example"},
                json=self.registration,
            ).status_code,
            403,
        )
        self.assertEqual(
            self.http.post(
                "/register",
                json={
                    **self.registration,
                    "redirect_uris": ["https://bad.example/callback"],
                },
            ).status_code,
            400,
        )
        self.assertIn("error", parse_qs(self.begin("https://bad.example/mcp").query))
        ticket = self.begin().fragment
        self.assertEqual(
            self.http.post("/api/connections/decide", json={}).status_code, 403
        )
        self.assertEqual(self.decide(ticket, selection=["unknown"]).status_code, 409)
        self.assertEqual(self.decide(ticket, selection=[]).status_code, 409)
        denied = self.decide(ticket, False).json()["redirect"]
        self.assertIn("error=access_denied", denied)
        self.assertEqual(self.decide(ticket).status_code, 410)
        expired = self.begin().fragment
        studio.app.state.oauth.pending[expired]["until"] = 0
        self.assertEqual(self.decide(expired).status_code, 410)
        self.assertFalse(self.http.get("/api/state").json()["connections"])

    def test_tokens_tools_and_revocation(self):
        memory.put(
            "flow", {**memory.get("flow", "sample"), "id": "other", "name": "Private"}
        )
        form = self.approve()
        self.assertEqual(
            self.http.post(
                "/token", data={**form, "code_verifier": "b" * 64}
            ).status_code,
            400,
        )
        self.assertEqual(
            self.http.post(
                "/token", data={**form, "resource": studio.BASE}
            ).status_code,
            400,
        )
        response = self.http.post("/token", data=form)
        self.assertEqual(response.status_code, 200, response.text)
        token = response.json()["access_token"]
        self.assertEqual(self.http.post("/token", data=form).status_code, 400)
        state = self.http.get("/api/state")
        self.assertNotIn(token, state.text)
        self.assertEqual(state.json()["connections"][0]["workflows"], ["sample"])
        tools = self.rpc(token, "tools/list").json()["result"]["tools"]
        self.assertEqual(
            {t["name"] for t in tools},
            {"list_workflows", "schedule_workflow", "remove_schedule"},
        )

        def call(name, **args):
            return self.rpc(
                token, "tools/call", {"name": name, "arguments": args}
            ).json()["result"]

        visible = call("list_workflows")
        self.assertIn("Weekly sales report", str(visible))
        self.assertNotIn("Private", str(visible))
        spec = {"frequency": "weekdays", "time": "08:00", "zone": "America/Toronto"}
        self.assertTrue(
            call("schedule_workflow", workflow_id="other", **spec)["isError"]
        )
        self.assertTrue(
            call(
                "schedule_workflow", workflow_id="sample", **{**spec, "time": "26:59"}
            )["isError"]
        )
        self.assertFalse(
            call("schedule_workflow", workflow_id="sample", **spec)["isError"]
        )
        self.assertEqual(memory.get("flow", "sample")["schedule"]["time"], "08:00")
        self.assertFalse(call("remove_schedule", workflow_id="sample")["isError"])
        self.assertNotIn("schedule", memory.get("flow", "sample"))
        refresh = {
            "client_id": self.client_id,
            "grant_type": "refresh_token",
            "refresh_token": response.json()["refresh_token"],
            "resource": MCP,
        }
        rotated = self.http.post("/token", data=refresh).json()
        self.assertEqual(self.http.post("/token", data=refresh).status_code, 400)
        self.assertEqual(self.rpc(token, "tools/list").status_code, 401)
        token = rotated["access_token"]
        self.assertFalse(
            call("schedule_workflow", workflow_id="sample", **spec)["isError"]
        )
        self.http.delete("/api/connections/" + self.client_id, headers=LOCAL)
        self.assertEqual(self.rpc(token, "tools/list").status_code, 401)
        self.assertEqual(
            self.http.post(
                "/token", data={**refresh, "refresh_token": rotated["refresh_token"]}
            ).status_code,
            400,
        )
        self.assertIn("schedule", memory.get("flow", "sample"))

    def test_reenable_does_not_restore_old_access(self):
        form = self.approve()
        token = self.http.post("/token", data=form).json()["access_token"]
        pending = self.begin().fragment
        self.access(False)
        self.access(True)
        self.assertEqual(self.decide(pending).status_code, 409)
        self.assertNotIn(
            "sample",
            self.rpc(
                token, "tools/call", {"name": "list_workflows", "arguments": {}}
            ).text,
        )
