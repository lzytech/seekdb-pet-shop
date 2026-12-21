"""业务服务层：权限校验 + 事务 + 异常处理 + 智能检索/问答。

所有写操作都在服务端做校验；前端隐藏按钮仅为体验优化，不是安全边界。
编号策略：业务主键（客户/在售宠物/会员宠物/订单/预约）由应用层在事务内取 MAX+1，
          保证编号连续可读，不受数据库自增缓存跳号影响。
"""
import os

import pymysql

from . import db
from .config import IMAGE_TOP_K, POINTS_PER_YUAN
from .db import DbPermissionError
from .embedding import embed_text, to_sql_vector
from .security import PermissionDenied, require, verify_password
from .search import hybrid_search, image_search

SIZES = ("小型", "中型", "大型")
PET_SIZES_BY_HINT = ("大型", "中型", "小型")
# 口语物种词 → 业务枚举；"大型犬"这类关键词里带的物种要一起生效
SPECIES_BY_HINT = {"犬": "犬", "狗": "犬", "猫": "猫"}

# 预约状态机：只能按业务顺序流转，避免"已完成的预约被改回待确认"
APPT_FLOW = {
    "待确认": {"已确认", "已取消"},
    "已确认": {"已完成", "已取消"},
    "已完成": set(),
    "已取消": set(),
}


# ----------------------------- 异常定义 -----------------------------
class AppError(Exception):
    """业务异常，message 可直接展示给用户。"""


class ValidationError(AppError):
    pass


class NotFoundError(AppError):
    pass


class ConflictError(AppError):
    pass


# ----------------------------- 工具函数 -----------------------------
def _int(v, field, minimum=None, maximum=None):
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise ValidationError(f"{field}必须是整数")
    if minimum is not None and n < minimum:
        raise ValidationError(f"{field}不能小于{minimum}")
    if maximum is not None and n > maximum:
        raise ValidationError(f"{field}不能大于{maximum}")
    return n


def _decimal(v, field, minimum=0.01):
    try:
        d = float(v)
    except (TypeError, ValueError):
        raise ValidationError(f"{field}必须是数字")
    if d < minimum:
        raise ValidationError(f"{field}必须大于等于{minimum}")
    return round(d, 2)


def _text(v, field, maxlen=500, required=True):
    s = (v or "").strip()
    if required and not s:
        raise ValidationError(f"{field}不能为空")
    if len(s) > maxlen:
        raise ValidationError(f"{field}长度不能超过{maxlen}")
    return s


def _phone(v):
    s = _text(v, "手机号", 20)
    if not (s.isdigit() and len(s) == 11):
        raise ValidationError("手机号必须是 11 位数字")
    return s


def _size(v, default="中型"):
    s = (v or "").strip() or default
    if s not in SIZES:
        raise ValidationError("体型只能是 小型/中型/大型")
    return s


def _next_id(cur, table, key):
    """事务内取号：保证业务编号连续（1,2,3…），不依赖数据库自增缓存。"""
    cur.execute(f"SELECT COALESCE(MAX({key}), 0) + 1 AS nid FROM {table}")
    return int(cur.fetchone()["nid"])


def _translate_db_error(e):
    """把数据库异常翻译成可展示的业务提示。"""
    if isinstance(e, DbPermissionError):
        return AppError("数据库层拒绝该操作：当前账号没有这项权限（权限不仅在界面控制，也在 SeekDB 账号层面生效）")
    if isinstance(e, pymysql.err.IntegrityError):
        code = e.args[0] if e.args else 0
        msg = str(e.args[1]) if len(e.args) > 1 else ""
        if code == 1062:
            if "phone" in msg:
                return ConflictError("该手机号已被登记，不能重复添加客户")
            if "username" in msg:
                return ConflictError("用户名已存在")
            if "order_goods" in msg:
                return ConflictError("同一订单中不允许重复添加同一商品")
            if "mpet" in msg:
                return ConflictError("该客户名下已有同名宠物，请换一个名字区分")
            return ConflictError("数据重复，违反唯一性约束")
        if code == 1452:
            return ValidationError("关联数据不存在，请检查客户/宠物/商品编号")
        if code == 1451:
            return ConflictError("该记录被其他业务引用，无法删除")
        if code == 3819:
            return ValidationError("数据不满足检查约束（如库存不能为负、积分不能为负、数量必须大于 0）")
        return ValidationError(f"数据校验失败：{msg[:80]}")
    return AppError(f"数据库操作失败：{e}")


# ----------------------------- 登录 -----------------------------
def login(username: str, password: str) -> dict:
    username = _text(username, "用户名", 50)
    row = db.query_one(
        "staff",
        "SELECT user_id, username, password_hash, real_name, role FROM staff_user WHERE username=%s",
        (username,),
    )
    if not row or not verify_password(password, row["password_hash"]):
        raise AppError("用户名或密码错误")
    return {"user_id": row["user_id"], "username": row["username"],
            "real_name": row["real_name"], "role": row["role"]}


# ----------------------------- 在售宠物（门店出售） -----------------------------
def list_pets(user, status=None, species=None, size=None, keyword=None):
    require(user, "pet:read")
    sql = ("SELECT pet_id, name, species, breed, size, age_month, gender, price, health_status, "
           "status, description, updated_at FROM pet WHERE 1=1")
    args = []
    if status:
        sql += " AND status=%s"
        args.append(status)
    if species:
        sql += " AND species=%s"
        args.append(species)
    if size:
        sql += " AND size=%s"
        args.append(size)
    if keyword:
        kw = keyword.strip()
        conds = ["name LIKE %s", "breed LIKE %s", "size LIKE %s"]
        cond_args = [f"%{kw}%"] * 3
        # 支持"大型犬/中型猫"这类口语：关键词里出现体型词时，按体型等值命中
        hit = next((s for s in PET_SIZES_BY_HINT if s in kw), None)
        if hit:
            conds.append("size=%s")
            cond_args.append(hit)
        # 口语里的物种词同样生效："大型犬"不该带出大型猫，"中型猫"不该带出中型犬
        sp_hit = next((sp for kw_hint, sp in SPECIES_BY_HINT.items() if kw_hint in kw), None)
        if sp_hit:
            if not species:
                sql += " AND species=%s"
                args.append(sp_hit)
            elif species != sp_hit:
                sql += " AND 1=0"  # 用户选择与关键词矛盾，返回空集而不是自我矛盾的混合结果
        sql += " AND (" + " OR ".join(conds) + ")"
        args += cond_args
    sql += " ORDER BY pet_id"
    return db.query(user["role"], sql, args)


def get_pet(user, pet_id):
    require(user, "pet:read")
    row = db.query_one(user["role"],
                       "SELECT * FROM pet WHERE pet_id=%s", (_int(pet_id, "宠物编号", 1),))
    if not row:
        raise NotFoundError("宠物不存在或已被移除")
    return row


def create_pet(user, data):
    require(user, "pet:write")
    name = _text(data.get("name"), "宠物名称", 50)
    species = data.get("species")
    if species not in ("犬", "猫", "其他"):
        raise ValidationError("物种只能是 犬/猫/其他")
    breed = _text(data.get("breed"), "品种", 50)
    size = _size(data.get("size"))
    age = _int(data.get("age_month"), "月龄", 0, 300)
    gender = data.get("gender", "公")
    if gender not in ("公", "母"):
        raise ValidationError("性别只能是 公/母")
    price = _decimal(data.get("price"), "价格")
    desc = _text(data.get("description"), "描述", 1000)
    vec = to_sql_vector(embed_text(f"{species}{breed}，{size}，{desc}"))
    try:
        with db.transaction("admin") as c, c.cursor() as cur:
            new_id = _next_id(cur, "pet", "pet_id")
            cur.execute(
                "INSERT INTO pet(pet_id, name, species, breed, size, age_month, gender, price, status,"
                " description, description_vec) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,'在售',%s,%s)",
                (new_id, name, species, breed, size, age, gender, price, desc, vec),
            )
        return new_id
    except Exception as e:
        raise _translate_db_error(e)


def update_pet(user, pet_id, data):
    require(user, "pet:write")
    pet = get_pet(user, pet_id)
    price = _decimal(data.get("price", pet["price"]), "价格")
    desc = _text(data.get("description", pet["description"]), "描述", 1000)
    breed = _text(data.get("breed", pet["breed"]), "品种", 50)
    size = _size(data.get("size", pet["size"]))
    status = data.get("status", pet["status"])
    if status not in ("在售", "已预订", "已售出"):
        raise ValidationError("状态只能是 在售/已预订/已售出")
    vec = to_sql_vector(embed_text(f"{pet['species']}{breed}，{size}，{desc}"))
    try:
        with db.transaction("admin") as c, c.cursor() as cur:
            cur.execute(
                "UPDATE pet SET breed=%s, size=%s, price=%s, description=%s, description_vec=%s,"
                " status=%s WHERE pet_id=%s",
                (breed, size, price, desc, vec, status, pet["pet_id"]),
            )
        return True
    except Exception as e:
        raise _translate_db_error(e)


def update_pet_status(user, pet_id, status):
    """店员也可执行的状态流转（数据库层只授予 status 列的 UPDATE 权限）。"""
    require(user, "pet:update_status")
    if status not in ("在售", "已预订", "已售出"):
        raise ValidationError("状态只能是 在售/已预订/已售出")
    pet = get_pet(user, pet_id)
    try:
        with db.transaction(user["role"]) as c, c.cursor() as cur:
            n = cur.execute("UPDATE pet SET status=%s WHERE pet_id=%s", (status, pet["pet_id"]))
            if n == 0:
                raise NotFoundError("宠物不存在")
        return True
    except NotFoundError:
        raise
    except Exception as e:
        raise _translate_db_error(e)


def delete_pet(user, pet_id):
    require(user, "pet:delete")
    pid = _int(pet_id, "宠物编号", 1)
    try:
        with db.transaction("admin") as c, c.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS n FROM pet_image WHERE pet_id=%s", (pid,))
            if cur.fetchone()["n"]:
                raise ConflictError("该宠物已登记门店图片，删除前请先清理图片向量（保护检索数据一致性）")
            n = cur.execute("DELETE FROM pet WHERE pet_id=%s", (pid,))
            if n == 0:
                raise NotFoundError("宠物不存在")
        return True
    except (ConflictError, NotFoundError):
        raise
    except Exception as e:
        raise _translate_db_error(e)


# ----------------------------- 会员宠物（客户自己的宠物，服务对象） -----------------------------
def list_member_pets(user, customer_id=None):
    require(user, "member_pet:read")
    sql = """
    SELECT m.member_pet_id, m.customer_id, c.name AS customer_name,
           m.name, m.species, m.breed, m.size, m.age_month, m.gender, m.note
    FROM member_pet m
    JOIN customer c ON c.customer_id = m.customer_id
    WHERE 1=1
    """
    args = []
    if customer_id:
        sql += " AND m.customer_id=%s"
        args.append(_int(customer_id, "客户编号", 1))
    sql += " ORDER BY m.member_pet_id"
    return db.query(user["role"], sql, args)


def create_member_pet(user, data):
    """登记会员宠物：必须挂在已存在的客户名下，同一客户下名字不能重复。"""
    require(user, "member_pet:write")
    customer_id = _int(data.get("customer_id"), "客户编号", 1)
    name = _text(data.get("name"), "宠物名字", 50)
    species = data.get("species")
    if species not in ("犬", "猫", "其他"):
        raise ValidationError("物种只能是 犬/猫/其他")
    breed = _text(data.get("breed"), "品种", 50)
    size = _size(data.get("size"))
    age = _int(data.get("age_month") or 0, "月龄", 0, 400)
    gender = data.get("gender", "公")
    if gender not in ("公", "母"):
        raise ValidationError("性别只能是 公/母")
    note = _text(data.get("note"), "备注", 255, required=False)
    try:
        with db.transaction(user["role"]) as c, c.cursor() as cur:
            cur.execute("SELECT customer_id FROM customer WHERE customer_id=%s", (customer_id,))
            if not cur.fetchone():
                raise NotFoundError("客户不存在，请先登记客户")
            new_id = _next_id(cur, "member_pet", "member_pet_id")
            cur.execute(
                "INSERT INTO member_pet(member_pet_id, customer_id, name, species, breed, size,"
                " age_month, gender, note) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (new_id, customer_id, name, species, breed, size, age, gender, note),
            )
        return new_id
    except (NotFoundError, ValidationError):
        raise
    except Exception as e:
        raise _translate_db_error(e)


# ----------------------------- 商品 -----------------------------
def list_goods(user, category=None, keyword=None):
    require(user, "goods:read")
    sql = ("SELECT goods_id, name, category, price, stock, status, description FROM goods WHERE 1=1")
    args = []
    if category:
        sql += " AND category=%s"
        args.append(category)
    if keyword:
        sql += " AND name LIKE %s"
        args.append(f"%{keyword}%")
    sql += " ORDER BY goods_id"
    return db.query(user["role"], sql, args)


def create_goods(user, data):
    require(user, "goods:write")
    name = _text(data.get("name"), "商品名称", 80)
    category = data.get("category")
    if category not in ("主粮", "零食", "玩具", "用品", "药品"):
        raise ValidationError("品类只能是 主粮/零食/玩具/用品/药品")
    price = _decimal(data.get("price"), "单价")
    stock = _int(data.get("stock", 0), "库存", 0, 100000)
    desc = _text(data.get("description"), "商品描述", 1000)
    vec = to_sql_vector(embed_text(f"{category} {name}。{desc}"))
    try:
        with db.transaction("admin") as c, c.cursor() as cur:
            new_id = _next_id(cur, "goods", "goods_id")
            cur.execute(
                "INSERT INTO goods(goods_id, name, category, price, stock, status, description,"
                " description_vec) VALUES(%s,%s,%s,%s,%s,'在售',%s,%s)",
                (new_id, name, category, price, stock, desc, vec),
            )
        return new_id
    except Exception as e:
        raise _translate_db_error(e)


def update_goods(user, goods_id, data):
    require(user, "goods:write")
    gid = _int(goods_id, "商品编号", 1)
    cur_row = db.query_one(user["role"], "SELECT * FROM goods WHERE goods_id=%s", (gid,))
    if not cur_row:
        raise NotFoundError("商品不存在")
    name = _text(data.get("name", cur_row["name"]), "商品名称", 80)
    category = data.get("category", cur_row["category"])
    price = _decimal(data.get("price", cur_row["price"]), "单价")
    stock = _int(data.get("stock", cur_row["stock"]), "库存", 0, 100000)
    desc = _text(data.get("description", cur_row["description"]), "商品描述", 1000)
    vec = to_sql_vector(embed_text(f"{category} {name}。{desc}"))
    try:
        with db.transaction("admin") as c, c.cursor() as cur:
            cur.execute(
                "UPDATE goods SET name=%s, category=%s, price=%s, stock=%s, description=%s,"
                " description_vec=%s WHERE goods_id=%s",
                (name, category, price, stock, desc, vec, gid),
            )
        return True
    except Exception as e:
        raise _translate_db_error(e)


def delete_goods(user, goods_id):
    require(user, "goods:delete")
    gid = _int(goods_id, "商品编号", 1)
    try:
        with db.transaction("admin") as c, c.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS n FROM order_item WHERE goods_id=%s", (gid,))
            if cur.fetchone()["n"]:
                raise ConflictError("该商品已被订单引用，不能删除（可改为下架）")
            n = cur.execute("DELETE FROM goods WHERE goods_id=%s", (gid,))
            if n == 0:
                raise NotFoundError("商品不存在")
        return True
    except (ConflictError, NotFoundError):
        raise
    except Exception as e:
        raise _translate_db_error(e)


# ----------------------------- 客户（统一会员制） -----------------------------
def list_customers(user):
    require(user, "customer:read")
    if user["role"] == "admin":
        sql = """
        SELECT c.customer_id, c.name, c.phone, c.points,
               v.redeemable, v.total_spent, v.points_earned, v.points_redeemed,
               s.real_name AS owner_staff
        FROM customer c
        JOIN v_customer_public v ON v.customer_id = c.customer_id
        LEFT JOIN staff_user s ON s.user_id = c.owner_staff_id
        ORDER BY c.customer_id
        """
        return db.query("admin", sql)
    # 店员：只读脱敏视图，看不到完整手机号
    return db.query("staff", "SELECT * FROM v_customer_public ORDER BY customer_id")


def create_customer(user, data):
    require(user, "customer:write")
    name = _text(data.get("name"), "客户姓名", 50)
    phone = _phone(data.get("phone"))
    try:
        with db.transaction(user["role"]) as c, c.cursor() as cur:
            new_id = _next_id(cur, "customer", "customer_id")
            cur.execute(
                "INSERT INTO customer(customer_id, name, phone, points, owner_staff_id)"
                " VALUES(%s,%s,%s,0,%s)",
                (new_id, name, phone, user["user_id"]),
            )
        return new_id
    except Exception as e:
        raise _translate_db_error(e)


def delete_customer(user, customer_id):
    require(user, "customer:delete")
    cid = _int(customer_id, "客户编号", 1)
    try:
        with db.transaction("admin") as c, c.cursor() as cur:
            for table, col, label in (("orders", "customer_id", "订单"),
                                      ("appointment", "customer_id", "预约"),
                                      ("member_pet", "customer_id", "会员宠物")):
                cur.execute(f"SELECT COUNT(*) AS n FROM {table} WHERE {col}=%s", (cid,))
                if cur.fetchone()["n"]:
                    raise ConflictError(f"该客户存在{label}记录，不能删除")
            n = cur.execute("DELETE FROM customer WHERE customer_id=%s", (cid,))
            if n == 0:
                raise NotFoundError("客户不存在")
        return True
    except (ConflictError, NotFoundError):
        raise
    except Exception as e:
        raise _translate_db_error(e)


# ----------------------------- 预约（对象是会员宠物） -----------------------------
def list_appointments(user):
    require(user, "appointment:read")
    sql = """
    SELECT a.appt_id, a.appt_time, a.service_type, a.status, a.note, a.staff_id,
           c.customer_id, c.name AS customer_name,
           m.name AS pet_name, m.species AS pet_species, m.breed, m.size,
           s.real_name AS staff_name
    FROM appointment a
    JOIN customer c   ON c.customer_id = a.customer_id
    JOIN member_pet m ON m.member_pet_id = a.member_pet_id
    JOIN staff_user s ON s.user_id = a.staff_id
    ORDER BY a.appt_time DESC, a.appt_id DESC
    """
    return db.query(user["role"], sql)


def create_appointment(user, data):
    """事务示例：校验会员宠物归属、时间冲突，再写预约。"""
    require(user, "appointment:write")
    customer_id = _int(data.get("customer_id"), "客户编号", 1)
    member_pet_id = _int(data.get("member_pet_id"), "会员宠物编号", 1)
    service = data.get("service_type")
    if service not in ("洗澡", "美容", "寄养", "疫苗", "体检"):
        raise ValidationError("服务类型不合法")
    appt_time = _text(data.get("appt_time"), "预约时间", 30)
    note = _text(data.get("note"), "备注", 255, required=False)
    try:
        with db.transaction(user["role"]) as c, c.cursor() as cur:
            cur.execute("SELECT customer_id FROM customer WHERE customer_id=%s", (customer_id,))
            if not cur.fetchone():
                raise NotFoundError("客户不存在")
            cur.execute(
                "SELECT member_pet_id, customer_id, name FROM member_pet WHERE member_pet_id=%s",
                (member_pet_id,),
            )
            mp = cur.fetchone()
            if not mp:
                raise NotFoundError("会员宠物不存在，请先在该客户名下登记宠物")
            if mp["customer_id"] != customer_id:
                raise ValidationError(
                    f"宠物《{mp['name']}》不属于客户 {customer_id}，预约人宠必须一致")
            cur.execute(
                "SELECT COUNT(*) AS n FROM appointment WHERE member_pet_id=%s AND appt_time=%s"
                " AND status<>'已取消'",
                (member_pet_id, appt_time),
            )
            if cur.fetchone()["n"]:
                raise ConflictError("该宠物在同一时间已有预约，请更换时间")
            new_id = _next_id(cur, "appointment", "appt_id")
            cur.execute(
                "INSERT INTO appointment(appt_id, customer_id, member_pet_id, staff_id, service_type,"
                " appt_time, status, note) VALUES(%s,%s,%s,%s,%s,%s,'待确认',%s)",
                (new_id, customer_id, member_pet_id, user["user_id"], service, appt_time, note),
            )
        return new_id
    except (NotFoundError, ValidationError, ConflictError):
        raise
    except Exception as e:
        raise _translate_db_error(e)


def update_appointment_status(user, appt_id, status):
    """店员/店长都可以推进预约状态：待确认 → 已确认 → 已完成，任一阶段可取消。"""
    require(user, "appointment:update_status")
    aid = _int(appt_id, "预约编号", 1)
    if status not in APPT_FLOW:
        raise ValidationError("预约状态只能是 待确认/已确认/已完成/已取消")
    try:
        with db.transaction(user["role"]) as c, c.cursor() as cur:
            cur.execute("SELECT status FROM appointment WHERE appt_id=%s", (aid,))
            row = cur.fetchone()
            if not row:
                raise NotFoundError("预约不存在")
            old = row["status"]
            if status == old:
                return True
            if status not in APPT_FLOW[old]:
                raise ConflictError(f"预约状态不能从「{old}」直接改为「{status}」"
                                    f"（允许：{'/'.join(sorted(APPT_FLOW[old])) or '无，已是终态'}）")
            cur.execute("UPDATE appointment SET status=%s WHERE appt_id=%s", (status, aid))
        return True
    except (NotFoundError, ConflictError, ValidationError):
        raise
    except Exception as e:
        raise _translate_db_error(e)


# ----------------------------- 订单（事务重点） -----------------------------
def list_orders(user):
    """订单列表：返回全部订单（不截断），由页面显示总条数。"""
    require(user, "order:read")
    sql = """
    SELECT o.order_id, o.total_amount, o.points_earned, o.status,
           SUBSTRING(CAST(o.created_at AS CHAR), 6, 11) AS created_at,
           c.name AS customer_name, s.real_name AS staff_name,
           COUNT(i.item_id) AS item_kinds,
           COALESCE(SUM(i.qty), 0) AS total_qty
    FROM orders o
    JOIN customer c   ON c.customer_id = o.customer_id
    JOIN staff_user s ON s.user_id = o.staff_id
    LEFT JOIN order_item i ON i.order_id = o.order_id
    GROUP BY o.order_id, o.total_amount, o.points_earned, o.status, o.created_at,
             c.name, s.real_name
    ORDER BY o.order_id DESC
    """
    return db.query(user["role"], sql)


def create_order(user, customer_id, items):
    """下单：写订单主表 + 明细 + 扣减库存，任一环节失败整体回滚。"""
    require(user, "order:write")
    cid = _int(customer_id, "客户编号", 1)
    if not items:
        raise ValidationError("订单至少包含一件商品")
    merged = {}
    for it in items:
        gid = _int(it.get("goods_id"), "商品编号", 1)
        qty = _int(it.get("qty"), "数量", 1, 999)
        merged[gid] = merged.get(gid, 0) + qty

    try:
        with db.transaction(user["role"]) as c, c.cursor() as cur:
            cur.execute("SELECT customer_id FROM customer WHERE customer_id=%s", (cid,))
            if not cur.fetchone():
                raise NotFoundError("客户不存在")

            total = 0.0
            lines = []
            for gid, qty in merged.items():
                cur.execute(
                    "SELECT name, price, stock, status FROM goods WHERE goods_id=%s", (gid,)
                )
                g = cur.fetchone()
                if not g:
                    raise NotFoundError(f"商品 {gid} 不存在")
                if g["status"] != "在售":
                    raise ValidationError(f"商品《{g['name']}》已下架，无法下单")
                total += float(g["price"]) * qty
                lines.append((gid, qty, float(g["price"])))

            order_id = _next_id(cur, "orders", "order_id")
            cur.execute(
                "INSERT INTO orders(order_id, customer_id, staff_id, total_amount, points_earned,"
                " status) VALUES(%s,%s,%s,%s,0,'待支付')",
                (order_id, cid, user["user_id"], round(total, 2)),
            )
            for gid, qty, price in lines:
                # 带条件的原子扣减：库存不足时影响 0 行，直接回滚整单
                affected = cur.execute(
                    "UPDATE goods SET stock = stock - %s WHERE goods_id=%s AND stock >= %s",
                    (qty, gid, qty),
                )
                if affected == 0:
                    cur.execute("SELECT name, stock FROM goods WHERE goods_id=%s", (gid,))
                    row = cur.fetchone()
                    raise ValidationError(
                        f"商品《{row['name']}》库存不足：剩余 {row['stock']}，需要 {qty}（事务已回滚，库存保持原值）"
                    )
                cur.execute(
                    "INSERT INTO order_item(order_id, goods_id, qty, unit_price) VALUES(%s,%s,%s,%s)",
                    (order_id, gid, qty, price),
                )
            return order_id, round(total, 2)
    except (NotFoundError, ValidationError, ConflictError):
        raise
    except Exception as e:
        raise _translate_db_error(e)


def order_detail(user, order_id):
    require(user, "order:read")
    oid = _int(order_id, "订单编号", 1)
    head = db.query_one(user["role"], """
        SELECT o.order_id, o.total_amount, o.points_earned, o.status, o.created_at,
               c.name AS customer_name, s.real_name AS staff_name
        FROM orders o
        JOIN customer c   ON c.customer_id = o.customer_id
        JOIN staff_user s ON s.user_id = o.staff_id
        WHERE o.order_id = %s
    """, (oid,))
    if not head:
        raise NotFoundError("订单不存在")
    items = db.query(user["role"], """
        SELECT i.goods_id, g.name, i.qty, i.unit_price, ROUND(i.qty * i.unit_price, 2) AS subtotal
        FROM order_item i JOIN goods g ON g.goods_id = i.goods_id
        WHERE i.order_id = %s
    """, (oid,))
    return head, items


def pay_order(user, order_id):
    """收款：订单置为已支付，并按「消费 1 元 = 10 积分」给客户加积分。"""
    require(user, "order:write")
    oid = _int(order_id, "订单编号", 1)
    try:
        with db.transaction(user["role"]) as c, c.cursor() as cur:
            cur.execute("SELECT status, total_amount, customer_id FROM orders WHERE order_id=%s", (oid,))
            row = cur.fetchone()
            if not row:
                raise NotFoundError("订单不存在")
            if row["status"] != "待支付":
                raise ConflictError(f"订单当前状态为 {row['status']}，不能重复支付")
            earned = int(float(row["total_amount"]) * POINTS_PER_YUAN)
            cur.execute(
                "UPDATE orders SET status='已支付', points_earned=%s WHERE order_id=%s",
                (earned, oid),
            )
            cur.execute(
                "UPDATE customer SET points = points + %s WHERE customer_id=%s",
                (earned, row["customer_id"]),
            )
        return earned
    except (NotFoundError, ConflictError):
        raise
    except Exception as e:
        raise _translate_db_error(e)


# ----------------------------- 积分兑换 -----------------------------
def list_redeem_items(user, only_on_shelf=True):
    require(user, "customer:read")
    sql = ("SELECT redeem_id, name, cost_points, item_type, stock, status, note "
           "FROM redeem_item")
    if only_on_shelf:
        sql += " WHERE status='上架'"
    sql += " ORDER BY cost_points, redeem_id"
    return db.query(user["role"], sql)


def list_redemptions(user, customer_id=None):
    require(user, "customer:read")
    sql = """
    SELECT r.redemption_id, r.customer_id, c.name AS customer_name,
           r.item_name, r.item_type, r.qty, r.points_cost, r.status, r.voucher_no,
           s.real_name AS staff_name,
           CASE WHEN r.used_at IS NULL THEN NULL
                ELSE SUBSTRING(CAST(r.used_at AS CHAR), 6, 11) END AS used_at,
           SUBSTRING(CAST(r.created_at AS CHAR), 6, 11) AS created_at
    FROM points_redemption r
    JOIN customer c   ON c.customer_id = r.customer_id
    JOIN staff_user s ON s.user_id = r.staff_id
    WHERE 1=1
    """
    args = []
    if customer_id:
        sql += " AND r.customer_id=%s"
        args.append(_int(customer_id, "客户编号", 1))
    sql += " ORDER BY r.redemption_id DESC"
    return db.query(user["role"], sql, args)


def redeem_points(user, customer_id, redeem_id):
    """积分兑换：扣积分 → 实物扣赠品库存 / 服务生成待使用服务券 → 写兑换记录，同一事务。"""
    require(user, "points:redeem")
    cid = _int(customer_id, "客户编号", 1)
    rid = _int(redeem_id, "兑换品编号", 1)
    try:
        with db.transaction(user["role"]) as c, c.cursor() as cur:
            cur.execute("SELECT name, points FROM customer WHERE customer_id=%s", (cid,))
            cu = cur.fetchone()
            if not cu:
                raise NotFoundError("客户不存在")
            cur.execute(
                "SELECT name, cost_points, item_type, stock, status FROM redeem_item WHERE redeem_id=%s",
                (rid,))
            item = cur.fetchone()
            if not item:
                raise NotFoundError("兑换品不存在")
            if item["status"] != "上架":
                raise ConflictError(f"兑换品《{item['name']}》已下架")
            cost = int(item["cost_points"])
            if cu["points"] < cost:
                raise ValidationError(
                    f"积分不足：{cu['name']} 当前 {int(cu['points'])} 分，"
                    f"兑换《{item['name']}》需要 {cost} 分")
            # 条件更新：并发下也不会把积分扣成负数
            affected = cur.execute(
                "UPDATE customer SET points = points - %s WHERE customer_id=%s AND points >= %s",
                (cost, cid, cost))
            if affected == 0:
                raise ConflictError("积分不足或已被其他操作扣减，请刷新后重试")

            status, voucher_no = "已发放", None
            if item["item_type"] == "实物":
                affected = cur.execute(
                    "UPDATE redeem_item SET stock = stock - 1 WHERE redeem_id=%s AND stock >= 1",
                    (rid,))
                if affected == 0:
                    raise ConflictError(
                        f"兑换品《{item['name']}》库存不足，请先补货（服务类兑换不受影响）")
            else:
                status = "待使用"
                cur.execute("SELECT COALESCE(MAX(redemption_id),0)+1 AS n FROM points_redemption")
                voucher_no = "SVC%04d" % int(cur.fetchone()["n"])

            cur.execute(
                "INSERT INTO points_redemption(customer_id, redeem_id, item_name, item_type, qty,"
                " points_cost, status, voucher_no, staff_id) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (cid, rid, item["name"], item["item_type"], 1, cost, status, voucher_no,
                 user["user_id"]))
            return {"cost": cost, "name": item["name"], "type": item["item_type"],
                    "status": status, "voucher_no": voucher_no}
    except (NotFoundError, ValidationError, ConflictError):
        raise
    except Exception as e:
        raise _translate_db_error(e)


def use_voucher(user, redemption_id):
    """服务券核销：待使用 → 已使用，实物兑换记录不能核销。"""
    require(user, "points:redeem")
    rid = _int(redemption_id, "兑换记录编号", 1)
    try:
        with db.transaction(user["role"]) as c, c.cursor() as cur:
            cur.execute(
                "SELECT item_name, item_type, status FROM points_redemption WHERE redemption_id=%s",
                (rid,))
            row = cur.fetchone()
            if not row:
                raise NotFoundError("兑换记录不存在")
            if row["item_type"] != "服务":
                raise ConflictError(f"《{row['item_name']}》是实物兑换，无需核销")
            if row["status"] == "已使用":
                raise ConflictError("该服务券已核销，不能重复使用")
            affected = cur.execute(
                "UPDATE points_redemption SET status='已使用', used_at=NOW()"
                " WHERE redemption_id=%s AND status='待使用'", (rid,))
            if affected == 0:
                raise ConflictError("该服务券当前状态不可核销")
        return row["item_name"]
    except (NotFoundError, ConflictError):
        raise
    except Exception as e:
        raise _translate_db_error(e)


# ----------------------------- 统计 -----------------------------
def dashboard(user):
    require(user, "stat:read")
    role = user["role"]
    stat = {"me": user}
    stat["pets_on_sale"] = db.query_one(role, "SELECT COUNT(*) n FROM pet WHERE status='在售'")["n"]
    stat["member_pets"] = db.query_one(role, "SELECT COUNT(*) n FROM member_pet")["n"]
    stat["goods_kinds"] = db.query_one(role, "SELECT COUNT(*) n FROM goods WHERE status='在售'")["n"]
    stat["customers"] = db.query_one(role, "SELECT COUNT(*) n FROM customer")["n"]
    stat["appts_today"] = db.query_one(
        role, "SELECT COUNT(*) n FROM appointment WHERE DATE(appt_time)=CURDATE() AND status<>'已取消'")["n"]
    stat["sales_total"] = float(db.query_one(
        role, "SELECT COALESCE(SUM(total_amount),0) s FROM orders WHERE status='已支付'")["s"])
    stat["redeem_count"] = db.query_one(role, "SELECT COUNT(*) n FROM points_redemption")["n"]
    stat["low_stock"] = db.query(
        role, "SELECT name, stock FROM goods WHERE stock < 30 ORDER BY stock LIMIT 5")
    stat["sales_by_category"] = db.query(role, """
        SELECT g.category, SUM(i.qty) qty, ROUND(SUM(i.qty*i.unit_price),2) amount
        FROM order_item i
        JOIN goods g  ON g.goods_id = i.goods_id
        JOIN orders o ON o.order_id = i.order_id
        WHERE o.status = '已支付'
        GROUP BY g.category
        ORDER BY amount DESC
    """)
    stat["top_customers"] = db.query(role, """
        SELECT c.name, COUNT(o.order_id) orders, ROUND(SUM(o.total_amount),2) amount,
               COALESCE(SUM(o.points_earned),0) points
        FROM customer c JOIN orders o ON o.customer_id = c.customer_id
        WHERE o.status = '已支付'
        GROUP BY c.customer_id, c.name
        ORDER BY amount DESC LIMIT 3
    """)
    # 店员/店长各自的工作量：本人接待的待办预约、本人本月开单数
    stat["my_pending_appts"] = db.query_one(role, """
        SELECT COUNT(*) n FROM appointment
        WHERE staff_id=%s AND status IN ('待确认','已确认')
    """, (user["user_id"],))["n"]
    stat["my_orders"] = db.query_one(role, """
        SELECT COUNT(*) n FROM orders
        WHERE staff_id=%s AND DATE_FORMAT(created_at,'%%Y-%%m')=DATE_FORMAT(CURDATE(),'%%Y-%%m')
    """, (user["user_id"],))["n"]
    return stat


# ----------------------------- 智能检索 / 问答 -----------------------------
def smart_search(user, target, keyword, filters=None):
    require(user, "search:use")
    keyword = _text(keyword, "检索内容", 200)
    filters = filters or {}
    rows = hybrid_search(
        user["role"], target, keyword,
        topk=8,
        status=filters.get("status"),
        species=filters.get("species"),
        category=filters.get("category"),
        max_price=float(filters["max_price"]) if filters.get("max_price") else None,
    )
    try:
        db.execute(user["role"],
                   "INSERT INTO search_log(user_id, target, query_text, result_count) VALUES(%s,%s,%s,%s)",
                   (user["user_id"], target, keyword[:255], len(rows)))
    except Exception:
        pass  # 日志失败不影响检索主流程
    return rows


def smart_answer(user, question, target="pet"):
    """RAG 问答：检索 → 组装结构化上下文 → 模板化生成可追溯答案。

    不依赖外部大模型 API，答案中的价格/状态/库存全部来自 SeekDB 查询结果，
    保证"回答有据可查、不做编造"。
    """
    require(user, "search:use")
    question = _text(question, "问题", 200)
    rows = smart_search(user, target, question)
    if not rows:
        return {"answer": f"没有在{'宠物' if target == 'pet' else '商品'}库中找到与「{question}」匹配的记录，"
                          f"建议换个说法，或补充品种、用途、预算等关键词。",
                "rows": [], "sources": []}

    top = rows[0]
    if target == "pet":
        intro = (f"围绕「{question}」，我在在售宠物库里检索到 {len(rows)} 只候选，最匹配的是"
                 f"【{top['name']}】（{top['species']}·{top['breed']}，{top['price']:.2f} 元，状态：{top['status']}）。")
        detail = [f"推荐理由：描述中「{r['description'][:40]}…」与你的需求语义相似度较高。"
                  f"（混合分 {r['hybrid_score']}, 向量距离 {r['vector_dist']}, BM25 {r['bm25_score']}）"
                  for r in rows[:3]]
        extra = "其余候选：" + "、".join(
            f"{r['name']}({r['breed']}, {r['price']:.0f}元)" for r in rows[3:])
        answer = "\n".join([intro] + detail + ([extra] if len(rows) > 3 else []))
    else:
        intro = (f"围绕「{question}」，我在商品库检索到 {len(rows)} 件候选，最匹配的是"
                 f"【{top['name']}】（{top['category']}，{top['price']:.2f} 元，库存 {top['stock']}）。")
        detail = [f"推荐理由：{r['description'][:40]}…（混合分 {r['hybrid_score']}, 向量距离 {r['vector_dist']}，BM25 {r['bm25_score']}）"
                  for r in rows[:3]]
        answer = "\n".join([intro] + detail)

    sources = [{"id": r["id"], "name": r["name"], "table": "pet" if target == "pet" else "goods"}
               for r in rows]
    return {"answer": answer, "rows": rows, "sources": sources}


# ----------------------------- 以图搜宠物（图像检索） -----------------------------
def search_pet_by_image(user, image_path, filters=None):
    """上传一张猫/狗照片 → CLIP 编码 → SeekDB 向量检索 → 带出宠物业务信息。

    对应实验 2 的图像搜索，但检索结果关联的是本系统真实业务表（pet / pet_image），
    而不是孤立的图片 Top-K 列表。
    """
    require(user, "search:use")
    from .clip import check_image_file, embed_image

    ok, info = check_image_file(image_path)
    if not ok:
        raise ValidationError(info)

    filters = filters or {}
    try:
        vec = embed_image(image_path)
    except Exception as e:
        raise AppError(f"图像特征提取失败：{e}")

    max_price = None
    if filters.get("max_price"):
        max_price = _decimal(filters["max_price"], "预算上限", minimum=0.0)

    status = filters.get("status") or None
    species = filters.get("species") or None
    if status and status not in ("在售", "已预订", "已售出"):
        raise ValidationError("状态筛选值非法")
    if species and species not in ("犬", "猫", "其他"):
        raise ValidationError("物种筛选值非法")

    try:
        rows = image_search(user["role"], vec, topk=IMAGE_TOP_K,
                            species=species, status=status, max_price=max_price)
    except Exception as e:
        if "1210" in str(e) or "Invalid argument" in str(e):
            raise AppError("图片向量库为空（尚未写入图片特征）：请先执行 scripts/embed_images.py 同步门店宠物图片向量")
        raise _translate_db_error(e)

    # 同一只宠物可能有多张图片命中，按 pet_id 聚合，保留最相似的一张
    merged, seen = [], set()
    for r in rows:
        if r["pet_id"] in seen:
            continue
        seen.add(r["pet_id"])
        merged.append(r)

    try:
        db.execute(user["role"],
                   "INSERT INTO search_log(user_id, target, query_text, result_count) VALUES(%s,%s,%s,%s)",
                   (user["user_id"], "pet", f"[以图搜图]{os.path.basename(image_path)[:200]}", len(merged)))
    except Exception:
        pass
    return merged
