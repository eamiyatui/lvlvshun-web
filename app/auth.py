"""Single authentication boundary for the web application."""

import os
from datetime import datetime
from typing import TYPE_CHECKING

from app.database import get_conn, hash_password, verify_password

if TYPE_CHECKING:
    from fastapi import Request


SESSION_SECRET_ENV = "LVLVSHUN_SESSION_SECRET"
BOOTSTRAP_PASSWORD_ENV = "LVLVSHUN_BOOTSTRAP_ADMIN_PASSWORD"


def get_session_secret() -> str:
    secret = os.environ.get(SESSION_SECRET_ENV, "").strip()
    if len(secret) < 32:
        raise RuntimeError(
            f"{SESSION_SECRET_ENV} must be configured with at least 32 characters"
        )
    return secret


def ensure_login_accounts() -> None:
    """Keep account state intact, disable trial access, and bootstrap only if empty."""
    conn = get_conn()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    admin = conn.execute(
        "SELECT id FROM users WHERE role = 'admin' ORDER BY id LIMIT 1"
    ).fetchone()

    if admin is None:
        bootstrap_password = os.environ.get(BOOTSTRAP_PASSWORD_ENV, "")
        if not bootstrap_password:
            conn.close()
            raise RuntimeError(
                "No administrator exists. Set "
                f"{BOOTSTRAP_PASSWORD_ENV} once to bootstrap the first administrator."
            )
        username = os.environ.get("LVLVSHUN_BOOTSTRAP_ADMIN_USERNAME", "总管理员").strip()
        conn.execute("""
            INSERT INTO users (
                username, password_hash, display_name, role, expires_at,
                is_active, created_at, updated_at
            ) VALUES (?, ?, ?, 'admin', '', 1, ?, ?)
        """, (username, hash_password(bootstrap_password), username, now, now))

    conn.execute("""
        UPDATE users
        SET is_active = 0, updated_at = ?
        WHERE role = 'trial' OR username IN ('测试账户', 'trial')
    """, (now,))
    conn.commit()
    conn.close()


def _is_expired(expires_at: str) -> bool:
    if not expires_at:
        return False
    try:
        return datetime.now() > datetime.strptime(expires_at, "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return True


def get_login_user(request: "Request"):
    user_id = request.session.get("user_id")
    username = request.session.get("username") or request.session.get("user")
    if not user_id and not username:
        return None

    conn = get_conn()
    if user_id:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    else:
        row = conn.execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()
    conn.close()

    if row is None or int(row["is_active"] or 0) != 1 or _is_expired(row["expires_at"] or ""):
        request.session.clear()
        return None
    return row


def authenticate_user(username: str, password: str):
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM users WHERE username = ?", ((username or "").strip(),)
    ).fetchone()
    conn.close()

    if row is None or not verify_password(password or "", row["password_hash"]):
        return None, "用户名或密码错误"
    if int(row["is_active"] or 0) != 1:
        return None, "账户已停用，请联系管理员"
    if _is_expired(row["expires_at"] or ""):
        return None, "账户已到期，请联系管理员"
    return row, ""


def start_user_session(request: "Request", user) -> None:
    request.session.clear()
    request.session.update({
        "user_id": user["id"],
        "username": user["username"],
        "user": user["username"],
        "role": user["role"] or "user",
    })


def require_login(request: "Request") -> bool:
    return get_login_user(request) is not None


def redirect_login():
    from fastapi.responses import RedirectResponse

    return RedirectResponse("/login", status_code=302)
