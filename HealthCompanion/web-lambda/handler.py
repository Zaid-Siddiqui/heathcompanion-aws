"""Hosted Health Companion web UI: one Lambda behind a Function URL.

GET  /               → index.html (bilingual chat page)
POST /api/auth       → Cognito sign-in (USER_PASSWORD_AUTH, handles NEW_PASSWORD_REQUIRED)
POST /api/chat       → verifies the Cognito access token, invokes the AgentCore Runtime,
                       collects the SSE stream and returns the full reply as JSON
GET  /api/health     → {"agent": "online"}

The Function URL itself is public (it serves a login page); every chat call needs a
valid Cognito access token, and the signed-in user's email prefix is the memory actor.
"""

from __future__ import annotations

import base64
import json
import os
import uuid
from pathlib import Path

import boto3

REGION = os.environ.get("AWS_REGION", "us-west-2")
RUNTIME_ARN = os.environ["RUNTIME_ARN"]
CLIENT_ID = os.environ["COGNITO_CLIENT_ID"]

_cognito = boto3.client("cognito-idp", region_name=REGION)
_agentcore = boto3.client("bedrock-agentcore", region_name=REGION)
_INDEX = (Path(__file__).parent / "index.html").read_text(encoding="utf-8")


def _resp(status: int, body, content_type="application/json; charset=utf-8"):
    if not isinstance(body, str):
        body = json.dumps(body, ensure_ascii=False)
    return {"statusCode": status, "headers": {"Content-Type": content_type, "Cache-Control": "no-store"}, "body": body}


def _json_body(event) -> dict:
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    return json.loads(raw)


def _auth(body: dict):
    email = (body.get("email") or "").strip()
    if body.get("session") and body.get("new_password"):
        r = _cognito.respond_to_auth_challenge(
            ClientId=CLIENT_ID, ChallengeName="NEW_PASSWORD_REQUIRED", Session=body["session"],
            ChallengeResponses={"USERNAME": email, "NEW_PASSWORD": body["new_password"]},
        )
    else:
        r = _cognito.initiate_auth(
            ClientId=CLIENT_ID, AuthFlow="USER_PASSWORD_AUTH",
            AuthParameters={"USERNAME": email, "PASSWORD": body.get("password", "")},
        )
    if r.get("ChallengeName") == "NEW_PASSWORD_REQUIRED":
        return _resp(200, {"challenge": "NEW_PASSWORD_REQUIRED", "session": r["Session"]})
    result = r.get("AuthenticationResult", {})
    return _resp(200, {"access_token": result.get("AccessToken"), "actor": email.split("@")[0]})


def _actor_from_token(event) -> str | None:
    auth = (event.get("headers") or {}).get("authorization") or ""
    if not auth.lower().startswith("bearer "):
        return None
    try:
        user = _cognito.get_user(AccessToken=auth[7:].strip())
    except Exception:  # noqa: BLE001 - expired/invalid token
        return None
    email = next((a["Value"] for a in user.get("UserAttributes", []) if a["Name"] == "email"), user["Username"])
    return email.split("@")[0]


def _chat(event, body: dict):
    actor = _actor_from_token(event)
    if not actor:
        return _resp(401, {"error": "sign in first"})
    prompt = (body.get("prompt") or "").strip()
    if not prompt:
        return _resp(400, {"error": "prompt is required"})
    session_id = (body.get("session_id") or uuid.uuid4().hex).ljust(33, "0")[:100]
    payload = {"prompt": prompt, "actor_id": actor}
    for k in ("patient_id", "language"):
        if body.get(k):
            payload[k] = body[k]
    r = _agentcore.invoke_agent_runtime(
        agentRuntimeArn=RUNTIME_ARN, runtimeSessionId=session_id,
        payload=json.dumps(payload).encode("utf-8"), contentType="application/json", accept="text/event-stream",
    )
    text = []
    for raw in r["response"].iter_lines():
        line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
        if not line.startswith("data:"):
            continue
        try:
            evt = json.loads(line[5:].strip())
        except json.JSONDecodeError:
            continue
        delta = evt.get("event", {}).get("contentBlockDelta", {}).get("delta", {})
        if "text" in delta:
            text.append(delta["text"])
    return _resp(200, {"reply": "".join(text), "session_id": session_id})


def handler(event, context):
    method = event.get("requestContext", {}).get("http", {}).get("method", "GET")
    path = event.get("rawPath", "/")
    try:
        if method == "GET" and path in ("/", "/index.html"):
            return _resp(200, _INDEX, "text/html; charset=utf-8")
        if method == "GET" and path == "/api/health":
            return _resp(200, {"agent": "online"})
        if method == "POST" and path == "/api/auth":
            return _auth(_json_body(event))
        if method == "POST" and path == "/api/chat":
            return _chat(event, _json_body(event))
        return _resp(404, {"error": "not found"})
    except _cognito.exceptions.NotAuthorizedException:
        return _resp(401, {"error": "wrong email or password"})
    except Exception as exc:  # noqa: BLE001 - surface to the UI without a stack trace
        return _resp(500, {"error": f"{type(exc).__name__}: {exc}"})
