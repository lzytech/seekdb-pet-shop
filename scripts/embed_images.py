"""把 assets/pets/ 下的门店宠物图片编码成 CLIP 向量写入 SeekDB（pet_image 表）。

用法（在 WSL 里，先确保 SeekDB 已启动）：
    bash scripts/run.sh scripts/embed_images.py            # 增量：只处理库里没有的图片
    bash scripts/run.sh scripts/embed_images.py --rebuild   # 全量重算

文件名约定： pet_<pet_id>_<序号>.jpg   →  归属 pet_id 对应的宠物（必须已存在于 pet 表）
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.clip import check_image_file, embed_image           # noqa: E402
from app.db import execute, query                            # noqa: E402
from app.embedding import to_sql_vector                      # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMAGE_DIR = os.path.join(ROOT, "assets", "pets")
PATTERN = re.compile(r"^pet_(\d+)_(\d+)\.(jpg|jpeg|png|webp|bmp)$", re.I)


def main():
    rebuild = "--rebuild" in sys.argv
    if not os.path.isdir(IMAGE_DIR):
        print(f"图片目录不存在：{IMAGE_DIR}")
        return

    if rebuild:
        execute("admin", "DELETE FROM pet_image WHERE source = '门店实拍'")
        print("已清空旧的门店图片向量，开始全量重算")

    existing = {r["file_name"] for r in query("admin", "SELECT file_name FROM pet_image")}
    pets = {r["pet_id"]: r for r in query("admin", "SELECT pet_id, name, breed FROM pet")}

    files = sorted(f for f in os.listdir(IMAGE_DIR) if PATTERN.match(f))
    ok = skip = fail = 0
    for fn in files:
        m = PATTERN.match(fn)
        pet_id = int(m.group(1))
        if not rebuild and fn in existing:
            skip += 1
            continue
        if pet_id not in pets:
            print(f"[跳过] {fn}：pet_id={pet_id} 不存在")
            fail += 1
            continue
        path = os.path.join(IMAGE_DIR, fn)
        valid, info = check_image_file(path)
        if not valid:
            print(f"[失败] {fn}：{info}")
            fail += 1
            continue
        try:
            vec = embed_image(path)
            execute("admin",
                    """INSERT INTO pet_image(pet_id, file_name, image_vec, source)
                       VALUES(%s, %s, %s, '门店实拍')
                       ON DUPLICATE KEY UPDATE image_vec = VALUES(image_vec)""",
                    (pet_id, fn, to_sql_vector(vec)))
            print(f"[写入] {fn}  →  宠物 {pet_id} {pets[pet_id]['name']}（{pets[pet_id]['breed']}）  {info}")
            ok += 1
        except Exception as e:                     # 单张失败不影响整体同步
            print(f"[失败] {fn}：{e}")
            fail += 1

    total = query("admin", "SELECT COUNT(*) AS c FROM pet_image")[0]["c"]
    covered = query("admin", "SELECT COUNT(DISTINCT pet_id) AS c FROM pet_image")[0]["c"]
    print(f"\n完成：写入 {ok} 张，跳过 {skip} 张，失败 {fail} 张；"
          f"库内共 {total} 张图片，覆盖 {covered} 只宠物")


if __name__ == "__main__":
    main()
