"""以图搜宠物验收演示：12 张"顾客实拍"照片 → SeekDB 图像向量检索 → 业务信息带出。

用法：bash scripts/run.sh scripts/demo_image_search.py

覆盖内容：
  1) 12 张不同品种照片的 Top-3 检索（验证向量检索真的能按"长得像"排序）
  2) 结构化筛选（物种 / 状态 / 价格）与图像相似度的组合
  3) 店员角色也能用（search:use），越权与异常输入的提示
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import services as svc                      # noqa: E402
from app.db import query_one                          # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QDIR = os.path.join(ROOT, "assets", "queries")

# 期望命中的宠物（用于核对检索效果）
EXPECT = {
    "q_bichon": "可乐", "q_corgi": "豆豆", "q_bordercol": "闪电", "q_golden": "球球",
    "q_ragdoll": "棉花", "q_orangecat": "布丁", "q_persian": "雪球", "q_lab": "旺财",
    "q_siamese": "芝麻", "q_shorthair": "奶糖", "q_villagedog": "大黄", "q_calico": "咪咪",
}

ADMIN = {"user_id": 1, "username": "admin", "real_name": "张店长", "role": "admin"}
STAFF = {"user_id": 2, "username": "staff01", "real_name": "李店员", "role": "staff"}

hit = 0
total = 0


def line(ch="=", n=78):
    print(ch * n)


def show(rows, limit=3):
    for i, r in enumerate(rows[:limit], 1):
        print(f"   {i}. {r['name']}（{r['species']}·{r['breed']}） "
              f"{r['price']:.0f}元 状态:{r['status']} "
              f"相似度={r['similarity']:.4f} 图像距离={r['image_dist']:.4f} 图片={r['file_name']}")


def main():
    global hit, total
    line()
    print("一、12 张顾客实拍照片，逐张做以图搜图（Top-3）")
    line()
    for key in sorted(EXPECT):
        path = os.path.join(QDIR, f"{key}.jpg")
        rows = svc.search_pet_by_image(ADMIN, path, {})
        total += 1
        ok = rows and rows[0]["name"] == EXPECT[key]
        hit += 1 if ok else 0
        print(f"\n[{key}.jpg] 期望最像：{EXPECT[key]}  → 实际 Top1："
              f"{rows[0]['name'] if rows else '无结果'}  {'✓' if ok else '✗'}")
        if rows:
            show(rows)

    line()
    print(f"检索命中率：{hit}/{total}")
    line()

    print("\n二、结构化筛选 + 图像相似度（同一张比熊照片）")
    q = os.path.join(QDIR, "q_bichon.jpg")
    for label, flt in [
        ("不限条件", {}),
        ("只要猫（物种=猫）", {"species": "猫"}),
        ("只要犬且在售", {"species": "犬", "status": "在售"}),
        ("只要犬且预算≤3000", {"species": "犬", "max_price": "3000"}),
        ("状态=已售出", {"status": "已售出"}),
    ]:
        rows = svc.search_pet_by_image(ADMIN, q, flt)
        print(f"\n· {label} → {len(rows)} 条结果")
        show(rows, 3)
        if not rows:
            print("   （无满足条件的宠物，系统给出空结果而不是报错）")

    print("\n三、权限与异常")
    rows = svc.search_pet_by_image(STAFF, q, {})
    print(f"· 店员 staff01 使用以图搜图：{len(rows)} 条结果，Top1={rows[0]['name']}（search:use 权限通过）")
    try:
        svc.search_pet_by_image(ADMIN, os.path.join(QDIR, "不存在.jpg"), {})
    except svc.AppError as e:
        print(f"· 上传不存在的文件 → {e}")
    bad = os.path.join(QDIR, "_bad.txt")
    open(bad, "w").write("not an image")
    try:
        svc.search_pet_by_image(ADMIN, bad, {})
    except svc.AppError as e:
        print(f"· 上传非图片文件 → {e}")
    os.remove(bad)
    try:
        svc.search_pet_by_image(ADMIN, q, {"species": "鸟"})
    except svc.AppError as e:
        print(f"· 非法筛选值 → {e}")

    cnt = query_one("admin", "SELECT COUNT(*) c FROM pet_image")["c"]
    cov = query_one("admin", "SELECT COUNT(DISTINCT pet_id) c FROM pet_image")["c"]
    print(f"\n库内图片 {cnt} 张，覆盖 {cov} 只宠物；向量索引：pet_image.vidx_image_vec（HNSW, L2）")
    line()
    print("以图搜宠物演示完成")


if __name__ == "__main__":
    main()
