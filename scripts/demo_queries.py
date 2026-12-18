"""命令行演示：业务 SQL + 混合检索 + 权限与事务验证（验收时可直接跑）。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import services as svc
from app.db import query, DbPermissionError
from app.search import hybrid_search


def hr(title):
    print("\n" + "=" * 68)
    print(title)
    print("=" * 68)


def main():
    admin = {"user_id": 1, "username": "admin", "real_name": "张店长", "role": "admin"}
    staff = {"user_id": 2, "username": "staff01", "real_name": "李店员", "role": "staff"}

    hr("1. 多表 JOIN：订单明细")
    for r in query("admin", """
        SELECT o.order_id, c.name AS customer, g.name AS goods, i.qty, i.unit_price
        FROM orders o JOIN customer c ON c.customer_id=o.customer_id
        JOIN order_item i ON i.order_id=o.order_id
        JOIN goods g ON g.goods_id=i.goods_id ORDER BY o.order_id, g.goods_id"""):
        print(r)

    hr("2. 聚合统计：各品类已支付销售额")
    for r in query("admin", """
        SELECT g.category, SUM(i.qty) qty, ROUND(SUM(i.qty*i.unit_price),2) amount
        FROM order_item i JOIN goods g ON g.goods_id=i.goods_id
        JOIN orders o ON o.order_id=i.order_id WHERE o.status='已支付'
        GROUP BY g.category ORDER BY amount DESC"""):
        print(r)

    hr("3. 混合检索：'不掉毛的小型犬'（向量 + BM25 + 结构化过滤）")
    for r in hybrid_search("staff", "pet", "不掉毛的小型犬", topk=5):
        print(f"  {r['name']:<4} {r['breed']:<8} 混合分={r['hybrid_score']:<8} "
              f"距离={r['vector_dist']} BM25={r['bm25_score']}")

    hr("4. 混合检索：'猫咪化毛 高蛋白猫粮'（商品）")
    for r in hybrid_search("staff", "goods", "猫咪化毛 高蛋白猫粮", topk=3):
        print(f"  {r['name']:<22} 混合分={r['hybrid_score']:<8} 距离={r['vector_dist']} BM25={r['bm25_score']}")

    hr("5. 智能问答（检索结果 + 业务字段拼装的答案）")
    ans = svc.smart_answer(admin, "我想找一只性格温顺适合新手养的猫", "pet")
    print(ans["answer"])

    hr("6. 权限：店员尝试删除宠物（服务端拦截）")
    try:
        svc.delete_pet(staff, 1)
    except Exception as e:
        print("  拦截成功：", e)

    hr("7. 权限：绕过服务层，直接用店员数据库账号 DELETE（数据库层拦截）")
    try:
        query("staff", "DELETE FROM pet WHERE pet_id=1")
        print("  未拦截（异常）")
    except DbPermissionError as e:
        print("  数据库拒绝：", str(e)[:110])

    hr("8. 隐私：店员读取客户手机号")
    for r in svc.list_customers(staff)[:3]:
        print("  店员视图：", r)
    for r in svc.list_customers(admin)[:3]:
        print("  店长视图：", r)

    hr("9. 事务：库存不足下单单据整体回滚")
    before = query("admin", "SELECT goods_id, name, stock FROM goods WHERE goods_id=1")[0]
    print("  下单前：", before)
    try:
        svc.create_order(staff, 1, [{"goods_id": 1, "qty": 200}])
    except Exception as e:
        print("  下单失败（预期）：", e)
    after = query("admin", "SELECT goods_id, name, stock FROM goods WHERE goods_id=1")[0]
    print("  下单后：", after)
    print("  库存未被扣除：", before["stock"] == after["stock"])

    hr("10. 事务：正常下单成功")
    before = query("admin", "SELECT stock FROM goods WHERE goods_id=1")[0]["stock"]
    oid, total = svc.create_order(staff, 1, [{"goods_id": 1, "qty": 2}, {"goods_id": 4, "qty": 1}])
    after = query("admin", "SELECT stock FROM goods WHERE goods_id=1")[0]["stock"]
    print(f"  订单号={oid} 金额={total} 库存 {before} -> {after}")

    hr("11. 索引与执行计划")
    for r in query("admin", "EXPLAIN SELECT pet_id FROM pet WHERE status='在售' AND species='猫' AND price<5000"):
        print("  ", r)


if __name__ == "__main__":
    main()
