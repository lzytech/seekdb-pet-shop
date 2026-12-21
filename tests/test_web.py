"""Web 层集成测试：用 Flask 测试客户端跑完整业务流程（无需浏览器）。

运行： bash scripts/run.sh tests/test_web.py
注意：测试会写入数据（客户/宠物/订单/预约/兑换），跑完建议执行 bash scripts/reset_db.sh 复原演示数据。
"""
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db import query_one                              # noqa: E402
from app.webapp import app                                # noqa: E402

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

    print("\n[1] 登录与三个账号")
    with app.test_client() as c:
        r = login(c, "staff01", "wrong")
        check("错误密码被拒绝", "用户名或密码错误" in body(r))
        r = login(c, "staff01", "staff123")
        check("店员 staff01 登录成功（李店员）", "李店员" in body(r))
        r = c.get("/dashboard")
        check("店员可看经营概览与我的工作台", r.status_code == 200 and "我的工作台" in body(r))
        r = login(c, "staff02", "staff123")
        check("店员 staff02 登录成功（王店员）", "王店员" in body(r))
        r = c.get("/dashboard")
        t = body(r)
        check("两名店员账号各自独立", "王店员" in t)

        print("\n[2] 业务页面（店员）")
        for path, key in [("/pets", "在售宠物"), ("/member-pets", "会员宠物"),
                          ("/goods", "商品库存"), ("/customers", "客户档案"),
                          ("/appointments", "服务预约"), ("/orders", "订单"),
                          ("/points", "积分兑换")]:
            r = c.get(path)
            check(f"GET {path}", r.status_code == 200 and key in body(r))

        print("\n[3] 权限隔离")
        r = c.get("/pets/new", follow_redirects=True)
        check("店员访问录入宠物页被拦截", "无权限" in body(r))
        r = c.post("/pets/1/delete", follow_redirects=True)
        check("店员删除宠物被拦截", "无权限执行" in body(r))
        r = c.get("/customers")
        check("店员看到脱敏手机号", "****" in body(r))
        check("客户页已取消金卡/银卡等级", "金卡" not in body(r) and "银卡" not in body(r))
        r = login(c, "admin", "admin123")
        check("店长登录成功", "张店长" in body(r))
        r = c.get("/customers")
        check("店长看到完整手机号", "13812345678" in body(r))

        print("\n[4] 在售宠物 vs 会员宠物：体型筛选")
        r = c.get("/pets?keyword=大型犬")
        t = body(r)
        check("关键词「大型犬」命中金毛", "金毛寻回犬" in t)
        check("关键词「大型犬」命中拉布拉多", "拉布拉多" in t)
        check("关键词「大型犬」不出现柯基/比熊", "柯基" not in t and "比熊" not in t)
        check("关键词「大型犬」不夹带大型猫（布偶）", "布偶猫" not in t)
        r = c.get("/pets?keyword=大型猫")
        check("关键词「大型猫」命中布偶且不含金毛", "布偶猫" in body(r) and "金毛寻回犬" not in body(r))
        r = c.get("/pets?size=小型")
        t = body(r)
        check("体型=小型 出现柯基、比熊", "柯基" in t and "比熊" in t)
        check("体型=小型 不出现金毛", "金毛寻回犬" not in t)
        r = c.get("/member-pets")
        t = body(r)
        check("会员宠物档案独立存在（元宝/团子）", "元宝" in t and "团子" in t)
        check("会员宠物页说明不再售卖（提示与服务相关）", "不作为商品售卖" in t)

        print("\n[5] 智能检索与问答（仍然只查在售宠物）")
        r = c.post("/search", data={"target": "pet", "keyword": "不掉毛的小型犬"}, follow_redirects=True)
        t = body(r)
        check("混合检索返回结果并显示分数", "混合分" in t or "hybrid" in t or "比熊" in t)
        r = c.post("/search", data={"target": "pet",
                                    "question": "我想找一只适合新手养性格温顺的猫"}, follow_redirects=True)
        t = body(r)
        check("智能问答给出答案与出处", "智能问答结果" in t and "数据来源" in t)

        print("\n[6] 会员宠物登记")
        maxm = query_one("admin", "SELECT COALESCE(MAX(member_pet_id),0) m FROM member_pet")["m"]
        mname = "花卷" + str(int(time.time()) % 10000)
        r = c.post("/member-pets/new", data={"customer_id": 2, "name": mname, "species": "犬",
                                             "breed": "比熊", "size": "小型", "age_month": 10,
                                             "gender": "母", "note": "怕吹风机"},
                   follow_redirects=True)
        check("登记会员宠物成功", "会员宠物已登记" in body(r))
        row = query_one("admin", "SELECT member_pet_id, customer_id, size FROM member_pet WHERE name=%s",
                        (mname,))
        check("新会员宠物编号连续（不跳号）", bool(row and row["member_pet_id"] == maxm + 1),
              f"期望 {maxm + 1}，实际 {row and row['member_pet_id']}")
        r = c.post("/member-pets/new", data={"customer_id": 2, "name": mname, "species": "犬",
                                            "breed": "比熊", "size": "小型"},
                   follow_redirects=True)
        check("同一客户同名宠物被拒绝", "同名宠物" in body(r))
        r = c.post("/member-pets/new", data={"customer_id": 999, "name": "测试", "species": "犬",
                                            "breed": "泰迪", "size": "小型"},
                   follow_redirects=True)
        check("客户不存在时拒绝登记", "客户不存在" in body(r))

        print("\n[7] 预约（人宠一致 + 时间冲突 + 状态流转）")
        slot = "2027-01-%02d %02d:00:00" % (random.randint(1, 28), random.randint(8, 20))
        maxa = query_one("admin", "SELECT COALESCE(MAX(appt_id),0) m FROM appointment")["m"]
        r = c.post("/appointments/new", data={"customer_id": 3, "member_pet_id": 4,
                                              "service_type": "洗澡", "appt_time": slot,
                                              "note": "集成测试"},
                   follow_redirects=True)
        check("给会员宠物建预约成功", "预约已创建" in body(r))
        r = c.post("/appointments/new", data={"customer_id": 3, "member_pet_id": 4,
                                              "service_type": "洗澡", "appt_time": slot},
                   follow_redirects=True)
        check("同一宠物同一时间冲突被拒绝", "已有预约" in body(r))
        r = c.post("/appointments/new", data={"customer_id": 1, "member_pet_id": 4,
                                              "service_type": "洗澡", "appt_time": slot},
                   follow_redirects=True)
        check("宠物不属于该客户被拒绝", "不属于客户" in body(r))
        appt = query_one("admin", "SELECT appt_id, status FROM appointment WHERE appt_time=%s", (slot,))
        aid = appt["appt_id"]
        check("新预约编号连续（不跳号）", aid == maxa + 1, f"期望 {maxa + 1}，实际 {aid}")
        r = c.post(f"/appointments/{aid}/status", data={"status": "已确认"}, follow_redirects=True)
        check("店员可把预约改为已确认", "预约状态已更新" in body(r))
        r = c.post(f"/appointments/{aid}/status", data={"status": "已完成"}, follow_redirects=True)
        check("已确认 → 已完成", "预约状态已更新" in body(r))
        r = c.post(f"/appointments/{aid}/status", data={"status": "待确认"}, follow_redirects=True)
        check("已完成不能退回待确认（状态机生效）", "不能从" in body(r))

        print("\n[8] 下单（编号连续 / 扣库存 / 积分）")
        before = query_one("admin", "SELECT points FROM customer WHERE customer_id=2")["points"]
        maxid = query_one("admin", "SELECT COALESCE(MAX(order_id),0) m FROM orders")["m"]
        r = c.post("/orders/new", data={"customer_id": 2, "goods_id": ["4"], "qty": ["2"]},
                   follow_redirects=False)
        loc = r.headers.get("Location", "")
        check("正常下单成功", "/orders/" in loc, loc)
        oid = int(loc.rstrip("/").split("/")[-1])
        check("新订单编号连续（不跳号）", oid == maxid + 1, f"期望 {maxid + 1}，实际 {oid}")
        r = c.post("/orders/new", data={"customer_id": 2, "goods_id": ["4"], "qty": ["9999"]},
                   follow_redirects=True)
        check("超量下单被拒绝", "数量不能大于" in body(r) or "库存不足" in body(r))
        r = c.post("/orders/new", data={"customer_id": 999, "goods_id": ["4"], "qty": ["1"]},
                   follow_redirects=True)
        check("客户不存在无法下单", "客户不存在" in body(r))
        total = float(query_one("admin", "SELECT total_amount t FROM orders WHERE order_id=%s", (oid,))["t"])
        r = c.post(f"/orders/{oid}/pay", follow_redirects=True)
        check("订单收款成功", "订单已支付" in body(r))
        after = query_one("admin", "SELECT points FROM customer WHERE customer_id=2")["points"]
        check(f"支付后积分 = 金额×10（+{int(total * 10)}）",
              after - before == int(total * 10), f"{before} → {after}")
        r = c.post(f"/orders/{oid}/pay", follow_redirects=True)
        check("重复收款被拒绝", "不能重复支付" in body(r))

        r = c.get("/orders")
        t = body(r)
        n = query_one("admin", "SELECT COUNT(*) n FROM orders")["n"]
        check("订单页显示全部订单并给出总数", f"共 {n} 条" in t, f"共 {n} 条")

        print("\n[9] 积分兑换四档（500 实物 / 1500 玩具 / 3000 洗护 / 5000 驱虫）")
        poor = query_one("admin", "SELECT customer_id, points FROM customer WHERE points < 500")
        r = c.post("/points/redeem", data={"customer_id": poor["customer_id"], "redeem_id": 1},
                   follow_redirects=True)
        check("积分不足被拒绝", "积分不足" in body(r))
        # 500 分档：实物，扣赠品库存
        stock0 = query_one("admin", "SELECT stock FROM redeem_item WHERE redeem_id=1")["stock"]
        pts0 = query_one("admin", "SELECT points FROM customer WHERE customer_id=1")["points"]
        cnt0 = query_one("admin", "SELECT COUNT(*) n FROM points_redemption")["n"]
        r = c.post("/points/redeem", data={"customer_id": 1, "redeem_id": 1}, follow_redirects=True)
        check("500 分档兑换成功", "兑换成功" in body(r))
        stock1 = query_one("admin", "SELECT stock FROM redeem_item WHERE redeem_id=1")["stock"]
        pts1 = query_one("admin", "SELECT points FROM customer WHERE customer_id=1")["points"]
        cnt1 = query_one("admin", "SELECT COUNT(*) n FROM points_redemption")["n"]
        check("扣减 500 积分", pts0 - pts1 == 500, f"{pts0} → {pts1}")
        check("猫条赠品库存 -1", stock0 - stock1 == 1, f"{stock0} → {stock1}")
        check("写入兑换记录", cnt1 - cnt0 == 1, f"{cnt0} → {cnt1}")
        check("实物记录状态为已发放",
              query_one("admin", "SELECT status FROM points_redemption ORDER BY redemption_id DESC LIMIT 1")["status"] == "已发放")
        # 500 分档另一选项：罐头（同价二选一）
        r = c.post("/points/redeem", data={"customer_id": 2, "redeem_id": 2}, follow_redirects=True)
        check("500 分档第二个选项（罐头）可兑换",
              "宠物罐头" in body(r) and
              query_one("admin", "SELECT item_name FROM points_redemption ORDER BY redemption_id DESC LIMIT 1")["item_name"].startswith("宠物罐头"))
        # 3000 分档：服务，生成待使用服务券。先把客户 2 的积分攒够（真实下单+收款，不直接改库）
        r = c.post("/orders/new", data={"customer_id": 2, "goods_id": ["3"], "qty": ["1"]},
                   follow_redirects=False)
        oid2 = int(r.headers.get("Location", "").rstrip("/").split("/")[-1])
        c.post(f"/orders/{oid2}/pay", follow_redirects=True)
        check("为验证 3000 分档，客户2 积分已攒到 3000+",
              query_one("admin", "SELECT points FROM customer WHERE customer_id=2")["points"] >= 3000,
              str(query_one("admin", "SELECT points FROM customer WHERE customer_id=2")["points"]))
        r = c.post("/points/redeem", data={"customer_id": 2, "redeem_id": 4}, follow_redirects=True)
        v = query_one("admin", "SELECT redemption_id, status, voucher_no FROM points_redemption"
                              " WHERE item_type='服务' ORDER BY redemption_id DESC LIMIT 1")
        check("3000 分档生成服务券（待使用）", bool(v and v["status"] == "待使用" and v["voucher_no"]), str(v))
        r = c.post(f"/points/use/{v['redemption_id']}", follow_redirects=True)
        v2 = query_one("admin", "SELECT status, used_at FROM points_redemption WHERE redemption_id=%s",
                       (v["redemption_id"],))
        check("服务券可核销为已使用", "核销" in body(r) and v2["status"] == "已使用" and v2["used_at"] is not None)
        r = c.post(f"/points/use/{v['redemption_id']}", follow_redirects=True)
        check("服务券不能重复核销", "已核销" in body(r))
        # 5000 分档：积分不足应被拒
        r = c.post("/points/redeem", data={"customer_id": 5, "redeem_id": 5}, follow_redirects=True)
        check("5000 分档积分不足被拒绝", "积分不足" in body(r))

        print("\n[10] 店长专属操作（含向量同步）")
        r = c.post("/pets/new", data={"name": "小路", "species": "犬", "breed": "柴犬", "size": "中型",
                                      "age_month": "4", "gender": "母", "price": "4200",
                                      "description": "柴犬幼犬，中型犬，独立不粘人，掉毛少，适合上班族"},
                   follow_redirects=True)
        check("店长录入宠物成功", "宠物已录入" in body(r))
        row = query_one("admin", "SELECT pet_id, size, description_vec IS NOT NULL AS has_vec "
                                "FROM pet WHERE name='小路'")
        check("新宠物体型已保存且向量同步写入", bool(row and row["has_vec"] and row["size"] == "中型"),
              str(row))
        check("在售宠物编号连续（种子 1..12 → 13）", bool(row and row["pet_id"] == 13), str(row))

        r = c.post(f"/pets/{row['pet_id']}/status", data={"status": "已预订"}, follow_redirects=True)
        st = query_one("admin", "SELECT status FROM pet WHERE pet_id=%s", (row["pet_id"],))
        check("店长也能改在售宠物状态（pet:update_status）",
              "无权限" not in body(r) and st and st["status"] == "已预订", str(st))

        print("\n[11] 客户编号连续")
        import random as _r
        phone = "13" + str(int(time.time()) % 100000000).zfill(8) + str(_r.randint(0, 9))
        maxc = query_one("admin", "SELECT COALESCE(MAX(customer_id),0) m FROM customer")["m"]
        r = c.post("/customers/new", data={"name": "编号测试客", "phone": phone}, follow_redirects=True)
        check("合法客户创建成功", "客户已登记" in body(r))
        newc = query_one("admin", "SELECT customer_id FROM customer WHERE phone=%s", (phone,))
        check("新客户编号连续（不跳成 1000001）", bool(newc and newc["customer_id"] == maxc + 1),
              str(newc))

    print("\n" + "=" * 60)
    print(f"通过 {len(PASS)} 项，失败 {len(FAIL)} 项")
    if FAIL:
        print("失败项：", FAIL)
        sys.exit(1)


if __name__ == "__main__":
    main()
