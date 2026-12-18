-- =============================================================
-- 宠物图片表：支撑"以图搜宠物"（CLIP ViT-B/32 图像向量，512 维）
--   图片向量与业务表通过 pet_id 外键强关联，
--   因此检索结果直接带出名称/品种/价格/状态，而不是孤立图片列表
-- 执行： docker exec -i seekdb mysql -h127.0.0.1 -P2881 -uroot < sql/05_pet_image.sql
-- =============================================================
CREATE TABLE IF NOT EXISTS pet_image (
    image_id   INT AUTO_INCREMENT PRIMARY KEY,
    pet_id     INT NOT NULL COMMENT '所属宠物，外键关联业务表',
    file_name  VARCHAR(200) NOT NULL COMMENT '图片文件名，位于 assets/pets/ 下，如 pet_5_1.jpg',
    image_vec  VECTOR(512) COMMENT 'CLIP ViT-B/32 图像向量（L2 归一化）',
    source     VARCHAR(50) DEFAULT '门店实拍' COMMENT '图片来源：门店实拍 / 素材库',
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_image_pet FOREIGN KEY (pet_id) REFERENCES pet(pet_id) ON DELETE CASCADE,
    UNIQUE KEY uk_image_file (pet_id, file_name),
    VECTOR INDEX vidx_image_vec (image_vec) WITH (DISTANCE=l2, TYPE=hnsw)
) COMMENT='宠物图片与图像向量';
