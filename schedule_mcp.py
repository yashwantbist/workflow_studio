"""Loopback OAuth consent and a schedule-only Streamable HTTP MCP server."""

import hashlib
import re
import secrets
import time
from typing import Literal
from urllib.parse import parse_qs, urlsplit

from fastapi import HTTPException
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizeError,
    RefreshToken,
    RegistrationError,
    TokenError,
    construct_redirect_uri,
)
from mcp.server.auth.settings import (
    AuthSettings,
    ClientRegistrationOptions,
    RevocationOptions,
)
from mcp.server.fastmcp import FastMCP
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from pydantic import BaseModel, Field

import memory as db

SCOPE = "schedules"
ACCESS_SECONDS = 3600
GRANT_SECONDS = 30 * 86400


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def eligible():
    return {
        f["id"]: f
        for f in db.all_items("flow")
        if f["kind"] in ("desktop", "browser")
        and f["approved"]
        and f["tested"]
        and f["auto"]
    }


def shared(grant, flows):
    return {
        key: f
        for key, f in flows.items()
        if key in grant["selection"]
        and grant["selection"][key] == f.get("access_version")
    }


class Decision(BaseModel):
    ticket: str = Field(max_length=100)
    allow: bool
    workflows: list[str] = Field(default_factory=list, max_length=500)


class LocalOAuth:
    """Single-user Studio. Pending browser requests and codes never survive a restart."""

    def __init__(self, base):
        self.base = base
        self.resource = base + "/mcp"
        self.pending = {}
        self.codes = {}

    def expire(self):
        now = time.time()
        self.pending = {k: v for k, v in self.pending.items() if v["until"] > now}
        self.codes = {k: v for k, v in self.codes.items() if v[0].expires_at > now}

    async def register_client(self, client_info):
        # Some native clients advertise web fallbacks too. Register and return
        # only the exact, port-specific callbacks usable by this local server.
        accepted = []
        for uri in client_info.redirect_uris or []:
            parts = urlsplit(str(uri))
            if (
                parts.scheme != "http"
                or parts.hostname not in {"127.0.0.1", "localhost", "::1"}
                or not parts.port
                or parts.username is not None
                or parts.fragment
                or {"code", "state", "error"} & parse_qs(parts.query).keys()
            ):
                continue
            accepted.append(uri)
        client_info.redirect_uris = accepted
        if not accepted or len(accepted) > 12:
            raise RegistrationError(
                "invalid_redirect_uri", "Register a local callback."
            )
        if len(client_info.model_dump_json()) > 16384:
            raise RegistrationError(
                "invalid_client_metadata", "Client information is too large."
            )
        db.put(
            "oauth_client",
            {
                "id": "client:" + client_info.client_id,
                "created": db.now(),
                "info": client_info.model_dump(mode="json"),
            },
        )

    async def get_client(self, client_id):
        row = db.get("oauth_client", "client:" + client_id)
        return OAuthClientInformationFull.model_validate(row["info"]) if row else None

    async def authorize(self, client, params):
        self.expire()
        if (
            params.resource != self.resource
            or not re.fullmatch(r"[a-zA-Z0-9_-]{43}", params.code_challenge)
            or (params.scopes and params.scopes != [SCOPE])
            or client.scope != SCOPE
        ):
            raise AuthorizeError(
                "invalid_request",
                "Use Studio's MCP resource, schedules scope and S256 PKCE.",
            )
        if len(self.pending) >= 64:
            raise AuthorizeError(
                "temporarily_unavailable",
                "Close old sign-in requests and retry in five minutes.",
            )
        ticket = secrets.token_urlsafe(32)
        self.pending[ticket] = {
            "until": time.time() + 300,
            "client": client,
            "params": params,
            "versions": {k: f.get("access_version") for k, f in eligible().items()},
        }
        return self.base + "/connect.html#" + ticket

    def lookup(self, ticket):
        self.expire()
        row = self.pending.get(ticket)
        if not row:
            raise HTTPException(
                410,
                "This request expired or was already used. Reconnect from your assistant.",
            )
        return row

    def review(self, ticket):
        row = self.lookup(ticket)
        return {
            "name": row["client"].client_name or "Unnamed client",
            "callback": str(row["params"].redirect_uri).split("?")[0],
            "workflows": [
                {"id": key, "name": f["name"], "kind": f["kind"]}
                for key, f in shared({"selection": row["versions"]}, eligible()).items()
            ],
        }

    def decide(self, data):
        row = self.lookup(data.ticket)
        params = row["params"]
        result = {"error": "access_denied"}
        if data.allow:
            permitted = shared({"selection": row["versions"]}, eligible())
            if not data.workflows or not set(data.workflows) <= permitted.keys():
                raise HTTPException(
                    409, "Choose an enabled workflow. Reconnect if permissions changed."
                )
            code = secrets.token_urlsafe(32)
            auth = AuthorizationCode(
                code=code,
                client_id=row["client"].client_id,
                scopes=[SCOPE],
                expires_at=time.time() + 60,
                code_challenge=params.code_challenge,
                redirect_uri=params.redirect_uri,
                resource=self.resource,
                redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            )
            self.codes[code] = (auth, {k: row["versions"][k] for k in data.workflows})
            result = {"code": code}
        del self.pending[data.ticket]
        return {
            "redirect": construct_redirect_uri(
                str(params.redirect_uri), state=params.state, **result
            )
        }

    async def load_authorization_code(self, client, authorization_code):
        self.expire()
        pair = self.codes.get(authorization_code)
        if pair and pair[0].client_id == client.client_id:
            return pair[0]

    async def exchange_authorization_code(self, client, authorization_code):
        self.expire()
        pair = self.codes.pop(authorization_code.code, None)
        if not pair or pair[0].client_id != client.client_id:
            raise TokenError("invalid_grant", "Reconnect to Studio.")
        grant = {
            "id": "grant:" + client.client_id,
            "created": db.now(),
            "client": client.client_id,
            "name": client.client_name or "Unnamed client",
            "selection": pair[1],
            "resource": self.resource,
            "expires": int(time.time()) + GRANT_SECONDS,
        }
        return self.issue(grant)

    def issue(self, grant):
        access, refresh = (
            grant["client"] + "." + secrets.token_urlsafe(32) for _ in range(2)
        )
        now = int(time.time())
        ttl = min(ACCESS_SECONDS, grant["expires"] - now)
        if ttl <= 0:
            raise TokenError("invalid_grant", "Reconnect to Studio.")
        grant.update(
            access=digest(access), refresh=digest(refresh), access_until=now + ttl
        )
        db.put("oauth_grant", grant)
        return OAuthToken(
            access_token=access, expires_in=ttl, refresh_token=refresh, scope=SCOPE
        )

    def resolve(self, token, kind):
        client_id = token.partition(".")[0]
        grant = db.get("oauth_grant", "grant:" + client_id)
        if (
            grant
            and grant["resource"] == self.resource
            and time.time() < grant["expires" if kind == "refresh" else "access_until"]
            and secrets.compare_digest(grant[kind], digest(token))
        ):
            return grant

    async def load_access_token(self, token):
        grant = self.resolve(token, "access")
        if grant:
            return AccessToken(
                token=token,
                client_id=grant["client"],
                scopes=[SCOPE],
                expires_at=grant["access_until"],
                resource=self.resource,
            )

    async def load_refresh_token(self, client, refresh_token):
        grant = self.resolve(refresh_token, "refresh")
        if grant and grant["client"] == client.client_id:
            return RefreshToken(
                token=refresh_token,
                client_id=client.client_id,
                scopes=[SCOPE],
                expires_at=grant["expires"],
            )

    async def exchange_refresh_token(self, client, refresh_token, scopes):
        grant = self.resolve(refresh_token.token, "refresh")
        if not grant or grant["client"] != client.client_id or scopes != [SCOPE]:
            raise TokenError("invalid_grant", "Reconnect to Studio.")
        return self.issue(grant)

    async def revoke_token(self, token):
        self.disconnect(token.client_id)

    def disconnect(self, client_id):
        self.pending = {
            k: v for k, v in self.pending.items() if v["client"].client_id != client_id
        }
        self.codes = {
            k: v for k, v in self.codes.items() if v[0].client_id != client_id
        }
        db.remove("grant:" + client_id)

    def connections(self):
        flows = eligible()
        return [
            {
                "id": row["client"],
                "name": row["name"],
                "created": row["created"],
                "expires": row["expires"],
                "workflows": list(shared(row, flows)),
            }
            for row in db.all_items("oauth_grant")
            if row["resource"] == self.resource and row["expires"] > time.time()
        ]

    def permitted(self):
        token = get_access_token()
        grant = self.resolve(token.token, "access") if token else None
        if not grant:
            raise ValueError("Reconnect this assistant in Studio.")
        return shared(grant, eligible())


def build_server(auth, update):
    server = FastMCP(
        "Workflow Studio Schedules",
        stateless_http=True,
        json_response=True,
        auth_server_provider=auth,
        auth=AuthSettings(
            issuer_url=auth.base,
            resource_server_url=auth.resource,
            required_scopes=[SCOPE],
            client_registration_options=ClientRegistrationOptions(
                enabled=True, valid_scopes=[SCOPE], default_scopes=[SCOPE]
            ),
            revocation_options=RevocationOptions(enabled=True),
        ),
    )

    @server.tool()
    async def list_workflows() -> list[dict]:
        """Show shared workflows and their current recurring schedules. Next times are UTC."""
        return [
            {
                "id": key,
                "name": f["name"],
                "kind": f["kind"],
                "schedule": f.get("schedule"),
            }
            for key, f in auth.permitted().items()
        ]

    def change(key, spec):
        if key not in auth.permitted():
            raise ValueError("This workflow is not shared with this assistant.")
        try:
            return update(key, spec)
        except HTTPException as exc:
            raise ValueError(exc.detail) from None

    @server.tool()
    async def schedule_workflow(
        workflow_id: str,
        frequency: Literal["hourly", "daily", "weekdays"],
        time: str,
        zone: str,
    ) -> dict:
        """Set or replace a real recurring run. Use HH:MM and an IANA timezone. Hourly uses MM."""
        if not re.fullmatch(r"[0-9]{2}:[0-9]{2}", time) or not 1 <= len(zone) <= 80:
            raise ValueError("Use HH:MM and a time zone such as America/Toronto.")
        return change(workflow_id, {"frequency": frequency, "time": time, "zone": zone})

    @server.tool()
    async def remove_schedule(workflow_id: str) -> str:
        """Stop future scheduled runs for one shared workflow."""
        change(workflow_id, None)
        return "Schedule removed"

    return server
