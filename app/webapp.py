"""Flask Web 应用：宠物店业务系统 + SeekDB 智能检索/问答。

启动： python -m app.webapp   （默认 http://127.0.0.1:5000）
账号： admin/admin123（店长）  staff01/staff123（店员）
"""
import os
import uuid

from flask import (Flask, flash, redirect, render_template, request, send_from_directory,
                   session, url_for)

from . import services as svc
from .config import ROLE_NAMES
from .security import PermissionDenied, require

app = Flask(__name__)
app.secret_key = os.getenv("APP_SECRET", "seekdb-pet-shop-demo-secret")

# 门店宠物图片目录（相对仓库根）与顾客上传目录
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS_DIR = os.path.join(ROOT_DIR, "assets")
UPLOAD_DIR = os.path.join(ASSETS_DIR, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)
ALLOWED_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


@app.route("/media/pets/<path:fn>")
def media_pets(fn):
    return send_from_directory(os.path.join(ASSETS_DIR, "pets"), fn)


@app.route("/media/uploads/<path:fn>")
def media_uploads(fn):
    return send_from_directory(UPLOAD_DIR, fn)



# ----------------------------- 会话与异常 -----------------------------
def current_user():
    u = session.get("user")
    return u


@app.context_processor
def inject_globals():
    return {"user": current_user(), "role_names": ROLE_NAMES}


@app.errorhandler(PermissionDenied)
def handle_permission(e):
    flash(str(e), "error")
    return redirect(request.referrer or url_for("dashboard"))


@app.errorhandler(svc.AppError)
def handle_app_error(e):
    flash(str(e), "error")
    return redirect(request.referrer or url_for("dashboard"))


@app.errorhandler(Exception)
def handle_unknown(e):
    app.logger.exception("未处理异常")
    flash(f"系统异常：{e}", "error")
    return redirect(request.referrer or url_for("login"))


def login_required(fn):
    from functools import wraps

    @wraps(fn)
    def wrapper(*a, **kw):
        if not current_user():
            flash("请先登录", "error")
            return redirect(url_for("login"))
        return fn(*a, **kw)

    return wrapper


# ----------------------------- 登录 -----------------------------
@app.route("/", methods=["GET"])
def index():
    return redirect(url_for("dashboard") if current_user() else url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        try:
            user = svc.login(request.form.get("username"), request.form.get("password"))
            session["user"] = user
            flash(f"欢迎回来，{user['real_name']}（{ROLE_NAMES[user['role']]}）", "ok")
            return redirect(url_for("dashboard"))
        except svc.AppError as e:
            flash(str(e), "error")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("已退出登录", "ok")
    return redirect(url_for("login"))


# ----------------------------- 首页统计 -----------------------------
@app.route("/dashboard")
@login_required
def dashboard():
    return render_template("dashboard.html", stat=svc.dashboard(current_user()))


# ----------------------------- 宠物 -----------------------------
@app.route("/pets")
@login_required
def pets():
    rows = svc.list_pets(current_user(),
                         status=request.args.get("status") or None,
                         species=request.args.get("species") or None,
                         keyword=request.args.get("keyword") or None)
    return render_template("list_page.html", title="宠物档案", rows=rows,
                           columns=[("pet_id", "编号"), ("name", "名称"), ("species", "物种"),
                                    ("breed", "品种"), ("age_month", "月龄"), ("gender", "性别"),
                                    ("price", "价格"), ("health_status", "健康状况"), ("status", "状态")],
                           table="pet")


@app.route("/pets/new", methods=["GET", "POST"])
@login_required
def pet_new():
    require(current_user(), "pet:write")
    if request.method == "POST":
        svc.create_pet(current_user(), request.form)
        flash("宠物已录入，描述向量已同步写入 SeekDB", "ok")
        return redirect(url_for("pets"))
    return render_template("form_page.html", title="录入宠物",
                           fields=[("name", "名称", "text"), ("species", "物种(犬/猫/其他)", "text"),
                                   ("breed", "品种", "text"), ("age_month", "月龄", "number"),
                                   ("gender", "性别(公/母)", "text"), ("price", "价格", "number"),
                                   ("description", "描述（用于语义检索）", "textarea")])


@app.route("/pets/<int:pid>/status", methods=["POST"])
@login_required
def pet_status(pid):
    svc.update_pet_status(current_user(), pid, request.form.get("status"))
    flash("宠物状态已更新", "ok")
    return redirect(url_for("pets"))


@app.route("/pets/<int:pid>/delete", methods=["POST"])
@login_required
def pet_delete(pid):
    svc.delete_pet(current_user(), pid)
    flash("宠物已删除", "ok")
    return redirect(url_for("pets"))


# ----------------------------- 商品 -----------------------------
@app.route("/goods")
@login_required
def goods():
    rows = svc.list_goods(current_user(),
                          category=request.args.get("category") or None,
                          keyword=request.args.get("keyword") or None)
    return render_template("list_page.html", title="商品库存", rows=rows,
                           columns=[("goods_id", "编号"), ("name", "名称"), ("category", "品类"),
                                    ("price", "单价"), ("stock", "库存"), ("status", "状态")],
                           table="goods")


@app.route("/goods/new", methods=["GET", "POST"])
@login_required
def goods_new():
    require(current_user(), "goods:write")
    if request.method == "POST":
        svc.create_goods(current_user(), request.form)
        flash("商品已上架，描述向量已同步写入 SeekDB", "ok")
        return redirect(url_for("goods"))
    return render_template("form_page.html", title="新增商品",
                           fields=[("name", "名称", "text"), ("category", "品类(主粮/零食/玩具/用品/药品)", "text"),
                                   ("price", "单价", "number"), ("stock", "库存", "number"),
                                   ("description", "描述（用于语义检索）", "textarea")])


@app.route("/goods/<int:gid>/delete", methods=["POST"])
@login_required
def goods_delete(gid):
    svc.delete_goods(current_user(), gid)
    flash("商品已删除", "ok")
    return redirect(url_for("goods"))


# ----------------------------- 客户 -----------------------------
@app.route("/customers")
@login_required
def customers():
    rows = svc.list_customers(current_user())
    cols = [("customer_id", "编号"), ("name", "姓名"), ("level", "等级"), ("points", "积分")]
    if current_user()["role"] == "admin":
        cols.insert(2, ("phone", "手机号（管理员可见）"))
        cols.append(("owner_staff", "归属店员"))
    else:
        cols.insert(2, ("phone_masked", "手机号（脱敏）"))
    return render_template("list_page.html", title="客户档案", rows=rows, columns=cols, table="customer")


@app.route("/customers/new", methods=["GET", "POST"])
@login_required
def customer_new():
    if request.method == "POST":
        svc.create_customer(current_user(), request.form)
        flash("客户已登记", "ok")
        return redirect(url_for("customers"))
    return render_template("form_page.html", title="登记客户",
                           fields=[("name", "姓名", "text"), ("phone", "手机号（11 位）", "text"),
                                   ("level", "等级(普通/银卡/金卡)", "text")])


@app.route("/customers/<int:cid>/delete", methods=["POST"])
@login_required
def customer_delete(cid):
    svc.delete_customer(current_user(), cid)
    flash("客户已删除", "ok")
    return redirect(url_for("customers"))


# ----------------------------- 预约 -----------------------------
@app.route("/appointments")
@login_required
def appointments():
    rows = svc.list_appointments(current_user())
    return render_template("list_page.html", title="服务预约", rows=rows,
                           columns=[("appt_id", "编号"), ("appt_time", "时间"), ("customer_name", "客户"),
                                    ("pet_name", "宠物"), ("breed", "品种"), ("service_type", "服务"),
                                    ("status", "状态"), ("staff_name", "接待店员")],
                           table="appointment")


@app.route("/appointments/new", methods=["GET", "POST"])
@login_required
def appointment_new():
    if request.method == "POST":
        svc.create_appointment(current_user(), request.form)
        flash("预约已创建（已校验宠物存在性与时间冲突）", "ok")
        return redirect(url_for("appointments"))
    return render_template("form_page.html", title="创建预约",
                           fields=[("customer_id", "客户编号", "number"), ("pet_id", "宠物编号", "number"),
                                   ("service_type", "服务(洗澡/美容/寄养/疫苗/体检)", "text"),
                                   ("appt_time", "预约时间(YYYY-MM-DD HH:MM:SS)", "text"),
                                   ("note", "备注", "text")])


# ----------------------------- 订单 -----------------------------
@app.route("/orders")
@login_required
def orders():
    rows = svc.list_orders(current_user())
    return render_template("list_page.html", title="订单", rows=rows,
                           columns=[("order_id", "订单号"), ("customer_name", "客户"),
                                    ("staff_name", "开单店员"), ("total_amount", "金额"),
                                    ("item_kinds", "品类数"), ("total_qty", "总件数"),
                                    ("status", "状态"), ("created_at", "下单时间")],
                           table="order")


@app.route("/orders/new", methods=["GET", "POST"])
@login_required
def order_new():
    if request.method == "POST":
        items = []
        for gid, qty in zip(request.form.getlist("goods_id"), request.form.getlist("qty")):
            if gid and qty and int(qty) > 0:
                items.append({"goods_id": gid, "qty": qty})
        try:
            order_id, total = svc.create_order(current_user(), request.form.get("customer_id"), items)
            flash(f"下单成功：订单 {order_id}，金额 {total} 元，库存已扣减", "ok")
            return redirect(url_for("order_detail", oid=order_id))
        except svc.AppError as e:
            flash(str(e), "error")
    goods = svc.list_goods(current_user())
    return render_template("order_new.html", goods=goods)


@app.route("/orders/<int:oid>")
@login_required
def order_detail(oid):
    head, items = svc.order_detail(current_user(), oid)
    return render_template("order_detail.html", head=head, items=items)


@app.route("/orders/<int:oid>/pay", methods=["POST"])
@login_required
def order_pay(oid):
    svc.pay_order(current_user(), oid)
    flash("订单已支付，客户积分已累加", "ok")
    return redirect(url_for("order_detail", oid=oid))


# ----------------------------- 智能检索 / 问答 -----------------------------
@app.route("/search", methods=["GET", "POST"])
@login_required
def search():
    result = None
    target = request.values.get("target", "pet")
    keyword = request.values.get("keyword", "").strip()
    question = request.values.get("question", "").strip()
    filters = {
        "status": request.values.get("status") or None,
        "species": request.values.get("species") or None,
        "category": request.values.get("category") or None,
        "max_price": request.values.get("max_price") or None,
    }
    if request.method == "POST" and (keyword or question):
        try:
            if question:
                result = svc.smart_answer(current_user(), question, target)
            else:
                result = {"rows": svc.smart_search(current_user(), target, keyword, filters),
                          "answer": None, "sources": []}
        except svc.AppError as e:
            flash(str(e), "error")
    return render_template("search.html", target=target, keyword=keyword, question=question,
                           result=result, filters=filters)


# ----------------------------- 以图搜宠物（实验 2 图像检索） -----------------------------
@app.route("/image-search", methods=["GET", "POST"])
@login_required
def image_search_page():
    rows, preview, err, filters = None, None, None, {}
    filters = {
        "species": request.values.get("species") or None,
        "status": request.values.get("status") or None,
        "max_price": request.values.get("max_price") or None,
    }
    if request.method == "POST":
        f = request.files.get("image")
        if not f or not f.filename:
            err = "请选择一张宠物照片（JPG/PNG/WEBP）"
        else:
            ext = os.path.splitext(f.filename)[1].lower()
            if ext not in ALLOWED_IMAGE_EXT:
                err = f"不支持的图片格式：{ext or '未知'}，仅支持 JPG/PNG/WEBP"
            else:
                fn = f"{uuid.uuid4().hex[:12]}{ext}"
                path = os.path.join(UPLOAD_DIR, fn)
                f.save(path)
                try:
                    rows = svc.search_pet_by_image(current_user(), path, filters)
                    preview = url_for("media_uploads", fn=fn)
                except svc.AppError as e:
                    err = str(e)
    return render_template("image_search.html", rows=rows, preview=preview, err=err, filters=filters)



if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
