"""登录/会话：白名单用户名。create_session → opaque token；HTTP 层两种传法：
   - Cookie:   session_id=<token>   （浏览器 HTML 登录页使用）
   - Header:   Authorization: Bearer <token>   （REST API / App 使用）
   - WS query: /ws?token=<token>   （App 握手时方便传）
"""

from __future__ import annotations

import secrets
from typing import Optional

from fastapi import Depends, Header, Query, Request
from fastapi import HTTPException, WebSocket, status

from xianyu_monitor.models import User
from xianyu_monitor.store import UsersRepo, SessionsRepo

DEFAULT_SESSION_TTL = 60 * 60 * 24 * 7
SESSION_COOKIE = "session_id"
BEARER_PREFIX = "bearer "


def create_session(username: str, *, users: UsersRepo, sessions: SessionsRepo,
                   ttl_seconds: int = DEFAULT_SESSION_TTL) -> tuple[Optional[str], Optional[User]]:
    """若 username 在 users 白名单里 → 插入会话 → 返回 (token, user)；否则返回 (None, None)。"""
    if not username or not users.exists(username):
        return None, None
    user = users.get_by_username(username)
    if user is None or user.id is None:
        return None, None
    token = secrets.token_urlsafe(32)
    sessions.insert(token, user.id, ttl_seconds)
    users.touch_last_login(user.id)
    return token, user


def extract_token(
    cookie: Optional[str],
    authorization: Optional[str],
    query_token: Optional[str] = None,
) -> Optional[str]:
    """从 Cookie/Header/Query 三者中提取 token，优先级同参数顺序。"""
    if cookie:
        return cookie
    if authorization:
        low = authorization.lstrip()
        if low.lower().startswith(BEARER_PREFIX):
            return low[len(BEARER_PREFIX):].strip()
        return low.strip() or None
    if query_token:
        return query_token
    return None


def verify_token(token: str, sessions: SessionsRepo, users: UsersRepo) -> Optional[User]:
    """验证 token，返回对应 User 对象，失败返回 None。"""
    if not token:
        return None
    user_id = sessions.user_id_for_valid_token(token)
    if user_id is None:
        return None
    return users.get(user_id)


# ── FastAPI Depends ──────────────────────────────────────────────────────────

def _build_deps(users_repo: UsersRepo, sessions_repo: SessionsRepo):
    """返回 (require_current_user, require_admin_user, require_ws_user)。"""

    async def require_current_user(
        request: Request,
        authorization: Optional[str] = Header(default=None),
    ) -> User:
        cookie = request.cookies.get(SESSION_COOKIE)
        token = extract_token(cookie, authorization)
        user = verify_token(token, sessions_repo, users_repo) if token else None
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="unauthorized",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return user

    async def require_admin_user(
        user: User = Depends(require_current_user),
    ) -> User:
        if user.role != "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="forbidden",
            )
        return user

    async def require_ws_user(
        websocket: WebSocket,
        authorization: Optional[str] = Header(default=None),
        token: Optional[str] = Query(default=None),
    ) -> Optional[User]:
        """WS 握手前鉴权；失败返回 None（调用方负责关闭连接）。"""
        cookie = websocket.cookies.get(SESSION_COOKIE)
        t = extract_token(cookie, authorization, token)
        if not t:
            return None
        return verify_token(t, sessions_repo, users_repo)

    return require_current_user, require_admin_user, require_ws_user
