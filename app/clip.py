"""CLIP 图像/文本编码服务：openai/clip-vit-base-patch32（投影后 512 维）。

实验 2 的标准做法：用 CLIP 把图片编码成向量，存进向量库，检索时比较距离。
本系统把同一个 512 维空间里的图片向量落到 SeekDB 的 pet_image.image_vec（HNSW, L2），
用户上传一张猫/狗照片 → 编码 → 在库里找最相似的宠物图片 → 带出宠物业务字段。

注意两点：
1) 文本检索用 BGE（中文语义），图片检索用 CLIP（图-图 / 图-文），
   两者向量空间不同，必须放在不同的列里，不能混用。
2) 只依赖 transformers + PIL，不依赖 torchvision（CPU 环境下 torchvision 与 torch
   的 ABI 常常对不上，导致 `operator torchvision::nms does not exist`；CLIP 图像
   预处理用 PIL 即可，本环境里直接省掉 torchvision 更稳）。
"""
import os
import threading

# 国内网络建议设置 HF_ENDPOINT=https://hf-mirror.com
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

from .config import CLIP_DIM, CLIP_MODEL

_model = None
_processor = None
_lock = threading.Lock()


def get_model():
    """懒加载 CLIP，避免每次请求都重新读权重。"""
    global _model, _processor
    if _model is None:
        with _lock:
            if _model is None:
                from transformers import CLIPModel, CLIPProcessor
                _model = CLIPModel.from_pretrained(CLIP_MODEL)
                _model.eval()
                _processor = CLIPProcessor.from_pretrained(CLIP_MODEL)
    return _model, _processor


def _to_vec(feat):
    """统一取出 512 维张量并做 L2 归一化（归一化后 L2 距离与余弦距离单调等价）。"""
    import torch

    if hasattr(feat, "pooler_output"):          # 部分是 BaseModelOutput 包装
        feat = feat.pooler_output
    if feat.dim() > 1:
        feat = feat[0]
    feat = feat / feat.norm()
    vec = [float(x) for x in feat.tolist()]
    assert len(vec) == CLIP_DIM, f"CLIP 向量维度应为 {CLIP_DIM}，实际 {len(vec)}"
    return vec


def embed_image(image):
    """image: 文件路径或 PIL.Image。返回 512 维 L2 归一化向量。"""
    import torch
    from PIL import Image

    model, processor = get_model()
    if isinstance(image, str):
        image = Image.open(image).convert("RGB")
    else:
        image = image.convert("RGB")
    inputs = processor(images=image, return_tensors="pt")
    with torch.no_grad():
        vision = model.vision_model(pixel_values=inputs["pixel_values"])
        feat = model.visual_projection(vision.pooler_output)
    return _to_vec(feat)


def embed_image_text(text: str):
    """用 CLIP 文本塔编码（可做"一句话搜图"，作为以图搜图的补充）。"""
    import torch

    model, processor = get_model()
    inputs = processor(text=[text], return_tensors="pt", padding=True, truncation=True)
    with torch.no_grad():
        textout = model.text_model(input_ids=inputs["input_ids"],
                                   attention_mask=inputs.get("attention_mask"))
        feat = model.text_projection(textout.pooler_output)
    return _to_vec(feat)


def check_image_file(path: str):
    """校验图片可用性：能否解码、尺寸下限。返回 (ok, message)。"""
    from PIL import Image

    try:
        with Image.open(path) as im:
            im.verify()
        with Image.open(path) as im:
            w, h = im.size
    except Exception:
        return False, "图片格式不支持或文件已损坏（仅支持 JPG/PNG/WEBP）"
    if w < 64 or h < 64:
        return False, f"图片尺寸过小（{w}x{h}），无法提取有效特征"
    return True, f"{w}x{h}"
