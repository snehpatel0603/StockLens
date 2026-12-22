"""Optional Supabase accounts. Use only the publishable key and the caller's JWT."""

import os
import re
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, SecretStr

from . import yahoo

routes = APIRouter(prefix="/api")
HTTP = httpx.Client(timeout=10, follow_redirects=False)
COOKIE = "__Host-stocklens"


def settings():
    url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    key = os.getenv("SUPABASE_PUBLISHABLE_KEY", "").strip()
    if re.fullmatch(r"https://[a-z0-9-]+\.supabase\.co", url) and re.fullmatch(
        r"sb_publishable_[A-Za-z0-9_-]+", key
    ):
        return url, key
    return None


def call(method, path, *, token=None, body=None, params=None):
    config = settings()
    if not config:
        raise HTTPException(503, "Accounts are not configured.")
    url, key = config
    headers = {"apikey": key}
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        res = HTTP.request(
            method, url + path, headers=headers, json=body, params=params
        )
    except httpx.HTTPError:
        raise HTTPException(503, "Account service unavailable. Please retry.") from None
    if res.status_code == 429:
        raise HTTPException(429, "Too many attempts. Please wait and retry.")
    if path == "/auth/v1/token" and res.status_code in (400, 401, 403, 422):
        try:
            error = res.json()
        except ValueError:
            error = {}
        if isinstance(error, dict) and error.get("error_code") == "email_not_confirmed":
            raise HTTPException(
                403,
                "Your email is unconfirmed. Use your original confirmation link before signing in.",
            )
        raise HTTPException(
            401, "Incorrect email or password. New to StockLens? Choose Create account."
        )
    if res.status_code in (401, 403):
        raise HTTPException(401, "Please sign in again.")
    if res.status_code in (400, 422) and path == "/auth/v1/signup":
        raise HTTPException(
            400,
            "Signup could not be completed. Check email eligibility and password requirements.",
        )
    if res.status_code in (400, 422) and path.startswith("/auth/"):
        raise HTTPException(400, "Authentication request failed. Please retry.")
    if res.status_code == 409 and method == "POST" and path == "/rest/v1/watchlist":
        return None
    if not res.is_success:
        raise HTTPException(503, "Account service unavailable. Please retry.")
    if res.content:
        try:
            return res.json()
        except ValueError:
            raise HTTPException(502, "Account service returned invalid data.") from None
    return None


def session(request):
    token = request.cookies.get(COOKIE, "")
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,8192}", token):
        raise HTTPException(401, "Sign in to view your watchlist.")
    return token


class Credentials(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: SecretStr = Field(min_length=1, max_length=256)


def is_feed_owner(profile):
    allowed = os.getenv("STOCKLENS_ALPACA_USER_ID", "").strip()
    return bool(
        allowed and profile.get("email_confirmed_at") and profile.get("id") == allowed
    )


def use_alpaca(request):
    if not os.getenv("STOCKLENS_ALPACA_USER_ID") or not request.cookies.get(COOKIE):
        return False
    return is_feed_owner(call("GET", "/auth/v1/user", token=session(request)))


@routes.get("/account")
def account(request: Request):
    if not settings() or not request.cookies.get(COOKIE):
        return {
            "enabled": bool(settings()),
            "email": None,
            "team_notice": os.getenv("STOCKLENS_PUBLIC_SIGNUP") != "1",
        }
    try:
        profile = call("GET", "/auth/v1/user", token=session(request))
    except HTTPException as exc:
        if exc.status_code != 401:
            raise
        return {"enabled": True, "email": None}
    return {
        "enabled": True,
        "email": profile.get("email"),
        "alpaca": is_feed_owner(profile),
    }


@routes.post("/account/{action}")
def authenticate(
    action: Literal["signup", "login"], credentials: Credentials, response: Response
):
    login = action == "login"
    data = call(
        "POST",
        "/auth/v1/token" if login else "/auth/v1/signup",
        params={"grant_type": "password"} if login else None,
        body={
            "email": credentials.email.strip(),
            "password": credentials.password.get_secret_value(),
        },
    )
    if not data.get("access_token"):
        if login:
            raise HTTPException(401, "Sign-in failed.")
        return {"confirmation": True}
    response.set_cookie(
        COOKIE,
        data["access_token"],
        max_age=min(int(data["expires_in"]), 3600),
        secure=True,
        httponly=True,
        samesite="lax",
        path="/",
    )
    return {"confirmation": False}


@routes.delete("/account")
def logout(request: Request, response: Response):
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="lax")
    try:
        call(
            "POST", "/auth/v1/logout", token=session(request), params={"scope": "local"}
        )
    except HTTPException:
        # Always clear the browser session even if upstream revocation is offline.
        return {"revoked": False}
    return {"revoked": True}


@routes.get("/watchlist")
def watchlist(request: Request):
    return call(
        "GET",
        "/rest/v1/watchlist",
        token=session(request),
        params={"select": "symbol,added_at", "order": "added_at.desc,symbol.asc"},
    )


@routes.put("/watchlist/{symbol}")
def save(symbol: str, request: Request):
    code = yahoo.normalize(symbol)
    call("POST", "/rest/v1/watchlist", token=session(request), body={"symbol": code})
    return {"symbol": code}


@routes.delete("/watchlist/{symbol}")
def remove(symbol: str, request: Request):
    code = yahoo.normalize(symbol)
    call(
        "DELETE",
        "/rest/v1/watchlist",
        token=session(request),
        params={"symbol": "eq." + code},
    )
    return {"symbol": code}
