"""把宠物 / 商品的自然语言描述编码为 512 维向量并回写 SeekDB。

用法：
    python scripts/embed_sync.py            # 只补未生成向量的行
    python scripts/embed_sync.py --rebuild  # 全量重建
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db import query, transaction
from app.embedding import embed_texts, to_sql_vector

SPECS = [
    # table, 主键, 品类字段, 品种字段, 体型字段(可选), 描述字段
    ("pet", "pet_id", "species", "breed", "size", "description"),
    ("goods", "goods_id", "category", None, None, "description"),
]


def main(rebuild: bool):
    for table, pk, cat_field, breed_field, size_field, desc_field in SPECS:
        where = "" if rebuild else f" WHERE {desc_field}_vec IS NULL"
        rows = query("admin", f"SELECT {pk} AS id, {cat_field} AS cat, "
                              + (f"{breed_field} AS breed, " if breed_field else "")
                              + (f"{size_field} AS size, " if size_field else "")
                              + f"{desc_field} AS descr FROM {table}{where}")
        if not rows:
            print(f"[{table}] 无需要处理的记录")
            continue
        texts = []
        for r in rows:
            prefix = f"{r['cat']}{r.get('breed') or ''}"
            if r.get("size"):
                prefix += f"（{r['size']}）"
            texts.append(prefix + "，" + r["descr"])
        print(f"[{table}] 编码 {len(texts)} 条 ...")
        vecs = embed_texts(texts)
        with transaction("admin") as c, c.cursor() as cur:
            for r, v in zip(rows, vecs):
                cur.execute(f"UPDATE {table} SET {desc_field}_vec=%s WHERE {pk}=%s",
                            (to_sql_vector(v), r["id"]))
        print(f"[{table}] 完成，维度 {len(vecs[0])}")

    print("\n校验：")
    for table, pk, *_ in SPECS:
        n = query("admin", f"SELECT COUNT(*) n FROM {table} WHERE description_vec IS NOT NULL")[0]["n"]
        m = query("admin", f"SELECT COUNT(*) n FROM {table}")[0]["n"]
        print(f"  {table}: {n}/{m} 行已有向量")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild", action="store_true")
    main(ap.parse_args().rebuild)
