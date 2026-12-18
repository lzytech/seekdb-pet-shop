"""密码哈希与权限校验。"""
import hashlib
import hmac
import os
import secrets

from .config import PERMISSIONS

ITER = 120000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(8)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), ITER).hex()
    return f"pbkdf2_sha256${ITER}${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, it, salt, digest = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        calc = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(it)).hex()
        return hmac.compare_digest(calc, digest)
    except Exception:
        return False


class PermissionDenied(Exception):
    pass


def require(user: dict, perm: str):
    """服务端权限校验：前端隐藏按钮不算数，这里才是唯一可信入口。"""
    if perm not in PERMISSIONS.get(user["role"], set()):
        raise PermissionDenied(f"当前角色[{user['real_name']}/{user['role']}]无权限执行：{perm}")
