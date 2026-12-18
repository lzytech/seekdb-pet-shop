"""文本 Embedding 服务：BGE-small-zh-v1.5，输出 512 维 L2 归一化向量。

向量归一化后，SeekDB 的 L2 距离与余弦距离单调等价，
因此 `L2_DISTANCE(description_vec, q)` 越小 = 语义越接近。
"""
import os
import threading

from .config import EMBED_DIM, EMBED_MODEL

# 国内网络建议设置 HF_ENDPOINT=https://hf-mirror.com
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

_model = None
_lock = threading.Lock()


def get_model():
    global _model
    if _model is None:
        with _lock:
            if _model is None:
                from sentence_transformers import SentenceTransformer
                _model = SentenceTransformer(EMBED_MODEL, device="cpu")
    return _model


def embed_texts(texts):
    """批量编码，返回 list[list[float]]（已归一化）。"""
    vecs = get_model().encode(
        texts,
        batch_size=16,
        normalize_embeddings=True,
        show_progress_bar=False,
        convert_to_numpy=True,
    )
    out = [[float(x) for x in row] for row in vecs]
    for row in out:
        assert len(row) == EMBED_DIM, f"维度不符: {len(row)}"
    return out


def embed_text(text: str):
    return embed_texts([text])[0]


def to_sql_vector(vec) -> str:
    """把向量转成 SeekDB 可识别的字符串字面量。"""
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
