"""SeekDB 访问层：按角色选择数据库账号、事务封装、异常翻译。"""
from contextlib import contextmanager

import pymysql
from pymysql.cursors import DictCursor

from .config import ACCOUNTS, DB_HOST, DB_NAME, DB_PORT


class DbPermissionError(Exception):
    """数据库层权限拒绝（MySQL error 1142/1044/1143）。"""


SQL_DENIED_CODES = {1044, 1142, 1143}


def connect(role: str):
    acc = ACCOUNTS.get(role)
    if acc is None:
        raise ValueError(f"未知角色: {role}")
    try:
        return pymysql.connect(
            host=DB_HOST, port=DB_PORT,
            user=acc["user"], password=acc["password"],
            database=DB_NAME, charset="utf8mb4",
            cursorclass=DictCursor, autocommit=False,
        )
    except pymysql.err.OperationalError as e:
        if e.args and e.args[0] in SQL_DENIED_CODES:
            raise DbPermissionError(str(e)) from e
        raise


@contextmanager
def conn(role: str, autocommit: bool = True):
    c = connect(role)
    c.autocommit(autocommit)
    try:
        yield c
        if autocommit:
            c.commit()
    finally:
        c.close()


@contextmanager
def transaction(role: str):
    """多步骤业务操作统一事务：异常自动回滚。"""
    c = connect(role)
    c.autocommit(False)
    try:
        yield c
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


def query(role: str, sql: str, params=None) -> list[dict]:
    with conn(role) as c, c.cursor() as cur:
        try:
            cur.execute(sql, params or ())
            return cur.fetchall()
        except pymysql.err.OperationalError as e:
            if e.args and e.args[0] in SQL_DENIED_CODES:
                raise DbPermissionError(str(e)) from e
            raise


def query_one(role: str, sql: str, params=None):
    rows = query(role, sql, params)
    return rows[0] if rows else None


def execute(role: str, sql: str, params=None) -> int:
    with conn(role) as c, c.cursor() as cur:
        try:
            cur.execute(sql, params or ())
            return cur.rowcount
        except pymysql.err.OperationalError as e:
            if e.args and e.args[0] in SQL_DENIED_CODES:
                raise DbPermissionError(str(e)) from e
            raise


def execute_in(cur, sql: str, params=None) -> int:
    """在已开启的事务游标中执行。"""
    cur.execute(sql, params or ())
    return cur.rowcount
