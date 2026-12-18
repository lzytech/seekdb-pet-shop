"""Web 层集成测试：用 Flask 测试客户端跑完整业务流程（无需浏览器）。

运行： bash scripts/run.sh tests/test_web.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.webapp import app

PASS, FAIL = [], []


def check(name, cond, extra=""):
    (PASS if cond else FAIL).append(name)
    print(("  ✅ " if cond else "  ❌ ") + name + (f"  {extra}" if extra else ""))


def login(c, username, password):
    return c.post("/login", data={"username": username, "password": password},
                  follow_redirects=True)


def body(resp):
    return resp.get_data(as_text=True)


def main():
    app.config["TESTING"] = True

    print("\n[1] 登录与角色")
    with app.test_client() as c:
        r = login(c, "staff01", "wrong")
        check("错误密码被拒绝", "用户名或密码错误" in body(r))
        r = login(c, "staff01", "staff123")
        check("店员登录成功", "李店员" in body(r))
        r = c.get("/dashboard")
        check("店员可看经营概览", r.status_code == 200 and "在售宠物" in body(r))

        print("\n[2] 业务页面（店员）")
        for path, key in [("/pets", "宠物档案"), ("/goods", "商品库存"),
                          ("/customers", "客户档案"), ("/appointments", "服务预约"),
                          ("/orders", "订单")]:
            r = c.get(path)
            check(f"GET {path}", r.status_code == 200 and key in body(r))

        print("\n[3] 权限隔离（店员）")
        r = c.get("/pets/new", follow_redirects=True)
        check("店员访问录入宠物页被拦截", "无权限" in body(r))
        r = c.post("/pets/1/delete", follow_redirects=True)
        check("店员删除宠物被拦截", "无权限执行" in body(r))
        r = c.get("/customers")
        check("店员看到脱敏手机号", "****" in body(r))
        r = c.post("/login", data={"username": "admin", "password": "admin123"},
                   follow_redirects=True)
        check("店长登录成功", "张店长" in body(r))
        r = c.get("/customers")
        check("店长看到完整手机号", "13812345678" in body(r))

        print("\n[4] 智能检索与问答")
        r = c.post("/search", data={"target": "pet", "keyword": "不掉毛的小型犬"}, follow_redirects=True)
        t = body(r)
        check("混合检索返回结果并显示分数", "混合分" in t or "hybrid" in t or "比熊" in t)
        r = c.post("/search", data={"target": "pet",
                                    "question": "我想找一只适合新手养性格温顺的猫"}, follow_redirects=True)
        t = body(r)
        check("智能问答给出答案与出处", "智能问答结果" in t and "数据来源" in t)
        r = c.post("/search", data={"target": "goods", "keyword": "化毛 猫粮",
                                    "max_price": "200"}, follow_redirects=True)
        check("带价格过滤的商品检索", "猫粮" in body(r))

        print("\n[5] 异常处理")
        r = c.post("/customers/new", data={"name": "测试客户", "phone": "13812345678", "level": "普通"},
                   follow_redirects=True)
        check("重复手机号被拒绝", "该手机号已被登记" in body(r))
        r = c.post("/customers/new", data={"name": "测试客户", "phone": "123", "level": "普通"},
                   follow_redirects=True)
        check("非法手机号被拒绝", "11 位数字" in body(r))
        import time
        import random
        suffix = int(time.time()) % 100000 + random.randint(0, 999)
        r = c.post("/customers/new", data={"name": "新客户甲", "phone": "13" + str(suffix).zfill(9),
                                           "level": "普通"}, follow_redirects=True)
        check("合法客户创建成功", "客户已登记" in body(r))

        print("\n[6] 预约（事务 + 冲突检测）")
        slot = "2027-01-%02d %02d:00:00" % (random.randint(1, 28), random.randint(8, 20))
        r = c.post("/appointments/new", data={"customer_id": 1, "pet_id": 3,
                                             "service_type": "洗澡",
                                             "appt_time": slot, "note": "测试"},
                   follow_redirects=True)
        check("新建预约成功", "预约已创建" in body(r))
        r = c.post("/appointments/new", data={"customer_id": 1, "pet_id": 3,
                                             "service_type": "洗澡",
                                             "appt_time": slot, "note": "重复"},
                   follow_redirects=True)
        check("同一宠物同一时间冲突被拒绝", "已有预约" in body(r))
        r = c.post("/appointments/new", data={"customer_id": 999, "pet_id": 3,
                                             "service_type": "洗澡",
                                             "appt_time": "2026-12-26 10:00:00"},
                   follow_redirects=True)
        check("客户不存在被拒绝", "客户不存在" in body(r))

        print("\n[7] 下单（库存扣减 / 库存不足回滚）")
        r = c.post("/orders/new", data={"customer_id": 2,
                                        "goods_id": ["4"], "qty": ["2"]}, follow_redirects=True)
        t = body(r)
        check("正常下单成功", "下单成功" in t)
        r = c.post("/orders/new", data={"customer_id": 2,
                                        "goods_id": ["4"], "qty": ["9999"]}, follow_redirects=True)
        check("超量下单被拒绝", "数量不能大于" in body(r) or "库存不足" in body(r))
        r = c.post("/orders/new", data={"customer_id": 999,
                                        "goods_id": ["4"], "qty": ["1"]}, follow_redirects=True)
        check("客户不存在无法下单", "客户不存在" in body(r))

        print("\n[8] 店长专属操作（含向量同步）")
        r = c.post("/pets/new", data={"name": "小路", "species": "犬", "breed": "柴犬",
                                      "age_month": "4", "gender": "母", "price": "4200",
                                      "description": "柴犬幼犬，独立不粘人，掉毛少，适合上班族"},
                   follow_redirects=True)
        check("店长录入宠物成功", "宠物已录入" in body(r))
        from app.db import query_one
        row = query_one("admin", "SELECT pet_id, description_vec IS NOT NULL AS has_vec "
                                 "FROM pet WHERE name='小路'")
        check("新宠物向量已同步写入", bool(row and row["has_vec"]))
        r = c.post("/orders/new", data={"customer_id": 1, "goods_id": ["1"], "qty": ["1"]},
                   follow_redirects=False)
        loc = r.headers.get("Location", "")
        check("店长下单成功", "/orders/" in loc, loc)
        oid = loc.rstrip("/").split("/")[-1] if "/orders/" in loc else None
        if oid:
            r = c.post(f"/orders/{oid}/pay", follow_redirects=True)
            check("订单收款成功", "订单已支付" in body(r))
            r = c.post(f"/orders/{oid}/pay", follow_redirects=True)
            check("重复收款被拒绝", "不能重复支付" in body(r))

    print("\n" + "=" * 60)
    print(f"通过 {len(PASS)} 项，失败 {len(FAIL)} 项")
    if FAIL:
        print("失败项：", FAIL)
        sys.exit(1)


if __name__ == "__main__":
    main()
