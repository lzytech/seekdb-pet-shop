"""全局配置：SeekDB 连接信息、模型、角色权限矩阵。"""
import os

# ---------------- SeekDB 服务端（MySQL 协议） ----------------
DB_HOST = os.getenv("SEEKDB_HOST", "127.0.0.1")
DB_PORT = int(os.getenv("SEEKDB_PORT", "2881"))
DB_NAME = os.getenv("SEEKDB_DB", "pet_shop")

# 两类业务角色使用两个不同的数据库账号，权限在数据库层真实隔离
ACCOUNTS = {
    "admin": {"user": os.getenv("SEEKDB_ADMIN_USER", "pet_admin"),
              "password": os.getenv("SEEKDB_ADMIN_PWD", "Admin#2026")},
    "staff": {"user": os.getenv("SEEKDB_STAFF_USER", "pet_staff"),
              "password": os.getenv("SEEKDB_STAFF_PWD", "Staff#2026")},
}

# ---------------- Embedding ----------------
EMBED_MODEL = os.getenv("EMBED_MODEL", "BAAI/bge-small-zh-v1.5")
EMBED_DIM = 512

# ---------------- 图像检索（以图搜宠物，CLIP） ----------------
CLIP_MODEL = os.getenv("CLIP_MODEL", "openai/clip-vit-base-patch32")
CLIP_DIM = 512           # CLIP ViT-B/32 投影维度
IMAGE_TOP_K = 30         # 以图搜图的候选数（先按图片召回，再按宠物去重）

# ---------------- 混合检索参数 ----------------
VEC_TOP_K = 30          # 向量召回候选数
FTS_TOP_K = 30          # 全文召回候选数
W_VECTOR = 0.6          # 向量分数权重
W_FTS = 0.4             # BM25 分数权重

# ---------------- 角色权限矩阵（服务端强制校验） ----------------
PERMISSIONS = {
    "admin": {
        "pet:read", "pet:write", "pet:delete",
        "goods:read", "goods:write", "goods:delete",
        "customer:read", "customer:read_private", "customer:write", "customer:delete",
        "appointment:read", "appointment:write",
        "order:read", "order:write", "order:refund",
        "staff:manage", "stat:read", "search:use",
    },
    "staff": {
        "pet:read", "pet:update_status",
        "goods:read",
        "customer:read", "customer:write",
        "appointment:read", "appointment:write",
        "order:read", "order:write",
        "stat:read", "search:use",
    },
}

ROLE_NAMES = {"admin": "店长（管理员）", "staff": "店员"}
