"""Signing in and out, and who is signed in (Stage 6.4, ADR-0042)."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from documind import accounts
from documind.api.common import Api, Problem

COOKIE = "documind_session"
log = logging.getLogger("documind.api")


class SignIn(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=1024)


def routes(api: Api) -> APIRouter:
    routes = APIRouter()
    config = api.config
    accounts_on = api.accounts_on

    @routes.post("/v1/session")
    def sign_in(body: SignIn, response: Response) -> dict:
        if not accounts_on:
            raise Problem(404, "accounts_off", "Accounts are off (DOCUMIND_AUTH)")
        signed = accounts.sign_in(config.database_url, body.username, body.password)
        if signed is None:
            log.warning("sign-in refused", extra={"code": "sign_in_refused"})
            raise Problem(
                401,
                "sign_in_refused",
                "Wrong username or password, or the account is locked for a while",
            )
        token, principal = signed
        response.set_cookie(
            COOKIE,
            token,
            max_age=accounts.MAX_HOURS * 3600,
            path="/",
            secure=config.cookie_secure,
            httponly=True,
            samesite="strict",
        )
        log.info("signed in", extra={"user": principal.username, "code": "signed_in"})
        return {"username": principal.username, "role": principal.role}

    @routes.get("/v1/session")
    def who(request: Request) -> dict:
        principal = request.state.principal
        if not accounts_on:
            return {"auth": "off", "username": None, "role": None}
        return {"auth": "accounts", "username": principal.username, "role": principal.role}

    @routes.delete("/v1/session")
    def sign_out(request: Request, response: Response) -> dict:
        accounts.sign_out(config.database_url, request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE, path="/", secure=config.cookie_secure, httponly=True)
        return {"signed_out": True}

    return routes
