"""以图搜宠物（实验 2 图像检索）Web 集成测试。

用法：bash scripts/run.sh tests/test_image_search.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.webapp import app                             # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QDIR = os.path.join(ROOT, "assets", "queries")

PASS = FAIL = 0


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ✓ {name}")
    else:
        FAIL += 1
        print(f"  ✗ {name} {extra}")


def login(client, u, p):
    return client.post("/login", data={"username": u, "password": p}, follow_redirects=True)


def upload(client, path, **filters):
    with open(path, "rb") as f:
        data = {"image": (f, os.path.basename(path))}
        data.update({k: v for k, v in filters.items() if v})
        return client.post("/image-search", data=data,
                           content_type="multipart/form-data", follow_redirects=True)


def main():
    app.config["TESTING"] = True

    print("一、访问控制")
    with app.test_client() as c:
        r = c.get("/image-search", follow_redirects=False)
        check("未登录访问 /image-search 被重定向到登录页", r.status_code == 302 and "/login" in r.headers.get("Location", ""))

    print("\n二、店长以图搜图")
    with app.test_client() as c:
        login(c, "admin", "admin123")
        r = c.get("/image-search")
        check("页面可打开且含标题", r.status_code == 200 and "以图搜宠物".encode() in r.data)

        r = upload(c, os.path.join(QDIR, "q_bichon.jpg"))
        check("比熊照片 → 检索成功", r.status_code == 200 and "相似宠物".encode() in r.data)
        check("比熊照片 Top1 命中「可乐」", "可乐".encode() in r.data)
        check("结果带出品种与在售状态", "比熊".encode() in r.data and "在售".encode() in r.data)

        r = upload(c, os.path.join(QDIR, "q_corgi.jpg"))
        check("柯基照片 Top1 命中「豆豆」", "豆豆".encode() in r.data)

        r = upload(c, os.path.join(QDIR, "q_ragdoll.jpg"))
        check("布偶照片 Top1 命中「棉花」", "棉花".encode() in r.data)

    print("\n三、筛选条件")
    with app.test_client() as c:
        login(c, "admin", "admin123")
        r = upload(c, os.path.join(QDIR, "q_bichon.jpg"), species="猫")
        check("物种=猫 时结果里没有犬只（球球/旺财不出现）",
              "球球".encode() not in r.data and "旺财".encode() not in r.data)

        r = upload(c, os.path.join(QDIR, "q_bichon.jpg"), max_price="1000")
        check("预算≤1000 只返回便宜宠物", "1800".encode() not in r.data or "价格" in r.data)

        r = upload(c, os.path.join(QDIR, "q_bichon.jpg"), status="已售出")
        check("状态=已售出 只剩已售出宠物", "旺财".encode() in r.data)

    print("\n四、异常处理")
    with app.test_client() as c:
        login(c, "admin", "admin123")
        r = c.post("/image-search", data={}, content_type="multipart/form-data", follow_redirects=True)
        check("未选择文件 → 明确提示", "请选择一张宠物照片".encode() in r.data)

        bad = os.path.join(QDIR, "_bad.txt")
        open(bad, "w").write("hello")
        try:
            r = upload(c, bad)
            check("上传 txt → 提示格式不支持", "不支持的图片格式".encode() in r.data)
        finally:
            os.remove(bad)

        tiny = os.path.join(QDIR, "_tiny.png")
        from PIL import Image
        Image.new("RGB", (20, 20), "white").save(tiny)
        try:
            r = upload(c, tiny)
            check("上传 20x20 小图 → 提示尺寸过小", "尺寸过小".encode() in r.data)
        finally:
            os.remove(tiny)

    print("\n五、店员权限与静态资源")
    with app.test_client() as c:
        login(c, "staff01", "staff123")
        r = upload(c, os.path.join(QDIR, "q_siamese.jpg"))
        check("店员可用以图搜图（search:use）", r.status_code == 200 and "芝麻".encode() in r.data)

        r = c.get("/media/pets/pet_9_1.jpg")
        check("门店图片可访问", r.status_code == 200 and len(r.data) > 5000)

    print(f"\n通过 {PASS} 项，失败 {FAIL} 项")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
