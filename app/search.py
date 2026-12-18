"""SeekDB 混合检索：向量（HNSW, L2）+ 全文（BM25, ngram）+ 结构化过滤，一条 SQL 完成。"""
from .config import FTS_TOP_K, VEC_TOP_K, W_FTS, W_VECTOR
from .db import query
from .embedding import embed_text, to_sql_vector

# ---------------------------------------------------------------
# 混合检索 SQL 说明
#   v: 向量召回分支（HNSW 近似检索，先按距离取 Top-K 候选）
#   f: 全文召回分支（BM25，ngram 分词的 MATCH ... AGAINST）
#   外层：两路结果按主键合并，输出可解释的混合分数
#   结构化条件（状态、品类、价格）直接下推到两个分支，起到过滤作用
# ---------------------------------------------------------------
HYBRID_SQL_PET = """
SELECT p.pet_id AS id, p.name, p.species, p.breed, p.price, p.status,
       p.health_status, p.description,
       ROUND(v.dist, 6)     AS vector_dist,
       ROUND(f.bm25, 6)     AS bm25_score,
       ROUND(%(wv)s * (1 - LEAST(COALESCE(v.dist, 2), 2) / 2)
             + %(wf)s * (COALESCE(f.bm25, 0) / (1 + COALESCE(f.bm25, 0))), 6) AS hybrid_score
FROM pet p
LEFT JOIN (
    SELECT pet_id, L2_DISTANCE(description_vec, %(qv)s) AS dist
    FROM pet
    WHERE description_vec IS NOT NULL
      AND (%(status)s IS NULL OR status = %(status)s)
      AND (%(species)s IS NULL OR species = %(species)s)
      AND (%(max_price)s IS NULL OR price <= %(max_price)s)
    ORDER BY L2_DISTANCE(description_vec, %(qv)s) APPROXIMATE
    LIMIT %(kvec)s
) v ON v.pet_id = p.pet_id
LEFT JOIN (
    SELECT pet_id, MATCH(description) AGAINST(%(kw)s) AS bm25
    FROM pet
    WHERE MATCH(description) AGAINST(%(kw)s)
      AND (%(status)s IS NULL OR status = %(status)s)
      AND (%(species)s IS NULL OR species = %(species)s)
      AND (%(max_price)s IS NULL OR price <= %(max_price)s)
    LIMIT %(kfts)s
) f ON f.pet_id = p.pet_id
WHERE v.pet_id IS NOT NULL OR f.pet_id IS NOT NULL
ORDER BY hybrid_score DESC, f.bm25 DESC
LIMIT %(topk)s
"""

HYBRID_SQL_GOODS = """
SELECT g.goods_id AS id, g.name, g.category, g.price, g.stock, g.status, g.description,
       ROUND(v.dist, 6) AS vector_dist,
       ROUND(f.bm25, 6) AS bm25_score,
       ROUND(%(wv)s * (1 - LEAST(COALESCE(v.dist, 2), 2) / 2)
             + %(wf)s * (COALESCE(f.bm25, 0) / (1 + COALESCE(f.bm25, 0))), 6) AS hybrid_score
FROM goods g
LEFT JOIN (
    SELECT goods_id, L2_DISTANCE(description_vec, %(qv)s) AS dist
    FROM goods
    WHERE description_vec IS NOT NULL
      AND (%(category)s IS NULL OR category = %(category)s)
      AND (%(max_price)s IS NULL OR price <= %(max_price)s)
      AND status = '在售'
    ORDER BY L2_DISTANCE(description_vec, %(qv)s) APPROXIMATE
    LIMIT %(kvec)s
) v ON v.goods_id = g.goods_id
LEFT JOIN (
    SELECT goods_id, MATCH(description) AGAINST(%(kw)s) AS bm25
    FROM goods
    WHERE MATCH(description) AGAINST(%(kw)s)
      AND (%(category)s IS NULL OR category = %(category)s)
      AND (%(max_price)s IS NULL OR price <= %(max_price)s)
      AND status = '在售'
    LIMIT %(kfts)s
) f ON f.goods_id = g.goods_id
WHERE v.goods_id IS NOT NULL OR f.goods_id IS NOT NULL
ORDER BY hybrid_score DESC, f.bm25 DESC
LIMIT %(topk)s
"""


def hybrid_search(role: str, target: str, keyword: str, topk: int = 8,
                  status=None, species=None, category=None, max_price=None):
    """target: 'pet' | 'goods'。返回带分数的结构化结果。"""
    assert target in ("pet", "goods")
    qv = to_sql_vector(embed_text(keyword))
    sql = HYBRID_SQL_PET if target == "pet" else HYBRID_SQL_GOODS
    params = dict(
        qv=qv, kw=keyword, wv=W_VECTOR, wf=W_FTS,
        kvec=VEC_TOP_K, kfts=FTS_TOP_K, topk=topk,
        status=status, species=species, category=category, max_price=max_price,
    )
    try:
        return query(role, sql, params)
    except Exception as e:
        # 向量索引为空（尚未同步向量）时 SeekDB 会返回 1210，退化为纯 BM25
        if "1210" in str(e) or "Invalid argument" in str(e):
            return _bm25_only(role, target, keyword, topk, status, species, category, max_price)
        raise


def _bm25_only(role, target, keyword, topk, status, species, category, max_price):
    """降级路径：只走 BM25（保证系统在向量未同步时仍可用）。"""
    if target == "pet":
        sql = """
        SELECT pet_id AS id, name, species, breed, price, status, health_status, description,
               NULL AS vector_dist, ROUND(MATCH(description) AGAINST(%(kw)s), 6) AS bm25_score,
               ROUND(MATCH(description) AGAINST(%(kw)s) / (1 + MATCH(description) AGAINST(%(kw)s)), 6) AS hybrid_score
        FROM pet
        WHERE MATCH(description) AGAINST(%(kw)s)
          AND (%(status)s IS NULL OR status = %(status)s)
          AND (%(species)s IS NULL OR species = %(species)s)
          AND (%(max_price)s IS NULL OR price <= %(max_price)s)
        ORDER BY hybrid_score DESC LIMIT %(topk)s
        """
    else:
        sql = """
        SELECT goods_id AS id, name, category, price, stock, status, description,
               NULL AS vector_dist, ROUND(MATCH(description) AGAINST(%(kw)s), 6) AS bm25_score,
               ROUND(MATCH(description) AGAINST(%(kw)s) / (1 + MATCH(description) AGAINST(%(kw)s)), 6) AS hybrid_score
        FROM goods
        WHERE MATCH(description) AGAINST(%(kw)s) AND status = '在售'
          AND (%(category)s IS NULL OR category = %(category)s)
          AND (%(max_price)s IS NULL OR price <= %(max_price)s)
        ORDER BY hybrid_score DESC LIMIT %(topk)s
        """
    return query(role, sql, dict(kw=keyword, topk=topk, status=status,
                                 species=species, category=category, max_price=max_price))
