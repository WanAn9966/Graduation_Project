"""Signed session references and request-scoped member authorization."""

import re
from dataclasses import dataclass
from ipaddress import ip_address
from secrets import compare_digest, token_urlsafe
from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from itsdangerous import BadData, URLSafeTimedSerializer
from pydantic import BaseModel, ConfigDict, Field, HttpUrl
from sqlalchemy import text
from sqlalchemy.engine import Connection

from ..db.base import get_db

router = APIRouter(prefix="/session")
Database = Annotated[Connection, Depends(get_db, scope="function")]
COOKIE = "zhixu_session"
_USER_ID = r"^[^\s\x00]+$"
_hasher = PasswordHasher()


def _secure_cookie(origin: str) -> bool:
    try:
        url = HttpUrl(origin)
        if str(url) == f"{origin}/" and url.username is None and url.password is None:
            if url.scheme == "https":
                return True
            if url.host == "localhost" or ip_address(url.host.strip("[]")).is_loopback:
                return False
    except ValueError:
        pass
    raise ValueError("Origin 须为 HTTPS 来源或本机回环 HTTP 来源，不含路径和凭据")


def _matches(encoded: str, password: str) -> bool:
    try:
        return _hasher.verify(encoded, password)
    except VerifyMismatchError:
        return False
    except (InvalidHashError, VerificationError, UnicodeError):
        raise ValueError("账号口令哈希无效") from None


class Auth:
    def __init__(self, origin: str, secret: str, accounts: dict[str, str], max_age: int = 3600):
        self.secure = _secure_cookie(origin)
        if not isinstance(secret, str) or len(secret.strip()) < 32:
            raise ValueError("会话签名密钥至少需要 32 个字符")
        if type(max_age) is not int or max_age <= 0:
            raise ValueError("会话有效期须为正整数秒")
        if not isinstance(accounts, dict) or not accounts:
            raise ValueError("请配置本地账号")
        for uid, encoded in accounts.items():
            if not isinstance(uid, str) or not re.fullmatch(_USER_ID, uid):
                raise ValueError("账号 ID 无效")
            if not isinstance(encoded, str) or not encoded.startswith("$argon2id$") or _matches(encoded, ""):
                raise ValueError("请配置非空口令的 Argon2id 哈希")
        self.origin = origin
        self.max_age = max_age
        self.signer = URLSafeTimedSerializer(secret, salt=COOKIE)
        self.accounts = accounts.copy()

    def verify(self, user_id: str, password: str) -> bool:
        # Use an existing hash for equal-cost verification of unknown IDs.
        encoded = self.accounts.get(user_id, next(iter(self.accounts.values())))
        return _matches(encoded, password) and user_id in self.accounts


@dataclass(frozen=True)
class Actor:
    user_id: str
    class_id: str
    role: str
    student_code: str | None
    can_adjust: bool
    session_version: int


def _member(conn: Connection, user_id: str) -> Actor | None:
    row = conn.execute(text("""
        SELECT user_id, class_id, role, student_code, can_adjust, session_version
        FROM member WHERE user_id = :user_id AND enabled
    """), {"user_id": user_id}).mappings().one_or_none()
    return Actor(**row) if row is not None else None


@dataclass(frozen=True)
class _Session:
    csrf_token: str
    actor: Actor | None


def _session(request: Request, conn: Database) -> _Session | None:
    auth: Auth = request.app.state.auth
    cookie = request.cookies.get(COOKIE)
    if cookie is None:
        return None
    try:
        data = auth.signer.loads(cookie, max_age=auth.max_age)
    except BadData:
        return None
    if "user_id" not in data:
        return _Session(data["csrf_token"], None)
    actor = _member(conn, data["user_id"])
    if actor is None or actor.session_version != data["session_version"]:
        return None
    return _Session(data["csrf_token"], actor)


def get_actor(session: _Session | None = Depends(_session)) -> Actor:
    if session is None or session.actor is None:
        raise HTTPException(401, "请先登录")
    return session.actor


def require_csrf(request: Request, session: _Session | None = Depends(_session)) -> None:
    tokens = request.headers.getlist("X-CSRF-Token")
    if (session is None or request.headers.getlist("Origin") != [request.app.state.auth.origin]
            or len(tokens) != 1 or not compare_digest(tokens[0].encode(), session.csrf_token.encode())):
        raise HTTPException(403, "请求来源或防伪令牌无效")


def _reply(response: Response, auth: Auth, session: _Session, *, issue: bool) -> dict:
    actor = session.actor
    if issue:
        claims: dict[str, str | int] = {"csrf_token": session.csrf_token}
        if actor is not None:
            claims.update(user_id=actor.user_id, session_version=actor.session_version)
        response.set_cookie(COOKIE, auth.signer.dumps(claims), max_age=auth.max_age,
                            httponly=True, samesite="lax", secure=auth.secure)
    if actor is None:
        response.status_code = 401
        return {"csrf_token": session.csrf_token}
    return {
        "user_id": actor.user_id, "class_id": actor.class_id, "role": actor.role,
        "student_code": actor.student_code, "can_adjust": actor.can_adjust,
        "csrf_token": session.csrf_token,
    }


@router.get("")
def read_session(request: Request, response: Response, session: _Session | None = Depends(_session)):
    if session is None:
        return _reply(response, request.app.state.auth, _Session(token_urlsafe(32), None), issue=True)
    return _reply(response, request.app.state.auth, session, issue=False)


class Login(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    user_id: str = Field(pattern=_USER_ID)
    password: str = Field(min_length=1, repr=False)


@router.post("", dependencies=[Depends(require_csrf)])
def login(body: Login, request: Request, response: Response, conn: Database,
          current: _Session | None = Depends(_session)):
    if current is not None and current.actor is not None:
        raise HTTPException(409, "已有登录会话，请先退出当前账号")
    auth: Auth = request.app.state.auth
    content_type = request.headers.get("Content-Type")
    if content_type is None or content_type.partition(";")[0].strip().lower() != "application/json":
        raise HTTPException(422, "登录需要 JSON 请求")
    actor = _member(conn, body.user_id)
    if not auth.verify(body.user_id, body.password) or actor is None:
        raise HTTPException(401, "账号或口令错误")
    return _reply(response, auth, _Session(token_urlsafe(32), actor), issue=True)


@router.delete("", status_code=204)
def logout(request: Request, response: Response, conn: Database,
           actor: Actor = Depends(get_actor), _: None = Depends(require_csrf)):
    result = conn.execute(text("""
        UPDATE member SET session_version = session_version + 1
        WHERE user_id = :user_id AND enabled AND session_version = :version
    """), {"user_id": actor.user_id, "version": actor.session_version})
    if result.rowcount != 1:
        raise HTTPException(401, "会话已失效")
    response.delete_cookie(COOKIE, secure=request.app.state.auth.secure, httponly=True, samesite="lax")
