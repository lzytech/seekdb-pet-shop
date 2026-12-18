-- =============================================================
-- 基于 SeekDB 的智能宠物店管理系统 —— 建表脚本
-- 执行方式：
--   docker exec -i seekdb mysql -h127.0.0.1 -P2881 -uroot < sql/01_schema.sql
-- 说明：
--   1) 业务表使用关系模式（主键/外键/约束），满足 SQL 与事务要求；
--   2) 宠物、商品的 description 同时建立全文索引（BM25）与向量索引（HNSW）；
--   3) 向量列 description_vec 与业务字段同表，天然避免"业务库 / 向量库"双写不一致。
-- =============================================================

DROP DATABASE IF EXISTS pet_shop;
CREATE DATABASE pet_shop DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci;
USE pet_shop;

-- -------------------------------------------------------------
-- 1. 员工表（系统用户，权限控制的依据）
-- -------------------------------------------------------------
CREATE TABLE staff_user (
    user_id       INT AUTO_INCREMENT PRIMARY KEY,
    username      VARCHAR(50)  NOT NULL,
    password_hash VARCHAR(128) NOT NULL,
    real_name     VARCHAR(50)  NOT NULL,
    role          VARCHAR(10) NOT NULL DEFAULT 'staff' COMMENT 'admin=店长/管理员, staff=店员',
    CONSTRAINT ck_staff_role CHECK (role IN ('admin','staff')),
    phone         VARCHAR(20),
    created_at    DATETIME DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uk_staff_username (username)
) COMMENT='员工/系统用户';

-- -------------------------------------------------------------
-- 2. 客户表（含私有数据：手机号）
-- -------------------------------------------------------------
CREATE TABLE customer (
    customer_id    INT AUTO_INCREMENT PRIMARY KEY,
    name           VARCHAR(50) NOT NULL,
    phone          VARCHAR(20) NOT NULL COMMENT '私有数据，店员只可见脱敏视图',
    level          VARCHAR(10) NOT NULL DEFAULT '普通',
    CONSTRAINT ck_customer_level CHECK (level IN ('普通','银卡','金卡')),
    points         INT NOT NULL DEFAULT 0,
    owner_staff_id INT COMMENT '客户归属店员，用于数据隔离演示',
    created_at     DATETIME DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_customer_staff FOREIGN KEY (owner_staff_id) REFERENCES staff_user(user_id),
    UNIQUE KEY uk_customer_phone (phone)
) COMMENT='客户';

-- -------------------------------------------------------------
-- 3. 宠物表（业务对象 + 智能检索载体）
-- -------------------------------------------------------------
CREATE TABLE pet (
    pet_id          INT AUTO_INCREMENT PRIMARY KEY,
    name            VARCHAR(50)  NOT NULL,
    species         VARCHAR(10) NOT NULL,
    CONSTRAINT ck_pet_species CHECK (species IN ('犬','猫','其他')),
    breed           VARCHAR(50)  NOT NULL,
    age_month       INT,
    gender          VARCHAR(4) NOT NULL DEFAULT '公',
    CONSTRAINT ck_pet_gender CHECK (gender IN ('公','母')),
    price           DECIMAL(10,2) NOT NULL,
    health_status   VARCHAR(50)  NOT NULL DEFAULT '健康',
    status          VARCHAR(10) NOT NULL DEFAULT '在售',
    CONSTRAINT ck_pet_status CHECK (status IN ('在售','已预订','已售出')),
    description     TEXT COMMENT '自然语言描述，同时用于 BM25 与向量检索',
    description_vec VECTOR(512) COMMENT 'BGE-small-zh-v1.5 生成的 512 维归一化向量',
    created_at      DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at      DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    FULLTEXT INDEX ft_pet_desc (description) WITH PARSER ngram,
    VECTOR INDEX vidx_pet_vec (description_vec) WITH (DISTANCE=l2, TYPE=hnsw),
    KEY idx_pet_status (status),
    KEY idx_pet_species_price (species, price)
) COMMENT='宠物档案';

-- -------------------------------------------------------------
-- 4. 商品表
-- -------------------------------------------------------------
CREATE TABLE goods (
    goods_id        INT AUTO_INCREMENT PRIMARY KEY,
    name            VARCHAR(80)   NOT NULL,
    category        VARCHAR(10) NOT NULL,
    CONSTRAINT ck_goods_category CHECK (category IN ('主粮','零食','玩具','用品','药品')),
    price           DECIMAL(10,2) NOT NULL,
    stock           INT NOT NULL DEFAULT 0,
    status          VARCHAR(10) NOT NULL DEFAULT '在售',
    CONSTRAINT ck_goods_status CHECK (status IN ('在售','下架')),
    description     TEXT,
    description_vec VECTOR(512),
    created_at      DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at      DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    FULLTEXT INDEX ft_goods_desc (description) WITH PARSER ngram,
    VECTOR INDEX vidx_goods_vec (description_vec) WITH (DISTANCE=l2, TYPE=hnsw),
    KEY idx_goods_category (category),
    KEY idx_goods_status (status),
    CONSTRAINT ck_goods_stock CHECK (stock >= 0)
) COMMENT='商品';

-- -------------------------------------------------------------
-- 5. 服务预约表
-- -------------------------------------------------------------
CREATE TABLE appointment (
    appt_id      INT AUTO_INCREMENT PRIMARY KEY,
    customer_id  INT NOT NULL,
    pet_id       INT NOT NULL,
    staff_id     INT NOT NULL,
    service_type VARCHAR(10) NOT NULL,
    CONSTRAINT ck_appt_service CHECK (service_type IN ('洗澡','美容','寄养','疫苗','体检')),
    appt_time    DATETIME NOT NULL,
    status       VARCHAR(10) NOT NULL DEFAULT '待确认',
    CONSTRAINT ck_appt_status CHECK (status IN ('待确认','已完成','已取消')),
    note         VARCHAR(255),
    created_at   DATETIME DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_appt_customer FOREIGN KEY (customer_id) REFERENCES customer(customer_id),
    CONSTRAINT fk_appt_pet      FOREIGN KEY (pet_id)      REFERENCES pet(pet_id),
    CONSTRAINT fk_appt_staff    FOREIGN KEY (staff_id)    REFERENCES staff_user(user_id),
    KEY idx_appt_time (appt_time),
    KEY idx_appt_status (status)
) COMMENT='到店服务预约';

-- -------------------------------------------------------------
-- 6. 订单主表
-- -------------------------------------------------------------
CREATE TABLE orders (
    order_id     INT AUTO_INCREMENT PRIMARY KEY,
    customer_id  INT NOT NULL,
    staff_id     INT NOT NULL,
    total_amount DECIMAL(10,2) NOT NULL DEFAULT 0.00,
    status       VARCHAR(10) NOT NULL DEFAULT '待支付',
    CONSTRAINT ck_order_status CHECK (status IN ('待支付','已支付','已取消')),
    created_at   DATETIME DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_order_customer FOREIGN KEY (customer_id) REFERENCES customer(customer_id),
    CONSTRAINT fk_order_staff    FOREIGN KEY (staff_id)    REFERENCES staff_user(user_id),
    KEY idx_order_created (created_at),
    KEY idx_order_status (status)
) COMMENT='订单主表';

-- -------------------------------------------------------------
-- 7. 订单明细表
-- -------------------------------------------------------------
CREATE TABLE order_item (
    item_id    INT AUTO_INCREMENT PRIMARY KEY,
    order_id   INT NOT NULL,
    goods_id   INT NOT NULL,
    qty        INT NOT NULL,
    unit_price DECIMAL(10,2) NOT NULL,
    CONSTRAINT fk_item_order FOREIGN KEY (order_id) REFERENCES orders(order_id),
    CONSTRAINT fk_item_goods FOREIGN KEY (goods_id) REFERENCES goods(goods_id),
    CONSTRAINT ck_item_qty CHECK (qty > 0),
    UNIQUE KEY uk_order_goods (order_id, goods_id)
) COMMENT='订单明细';

-- -------------------------------------------------------------
-- 8. 店员可见的客户脱敏视图（私有数据隔离）
-- -------------------------------------------------------------
CREATE VIEW v_customer_public AS
SELECT customer_id,
       name,
       CONCAT(LEFT(phone, 3), '****', RIGHT(phone, 4)) AS phone_masked,
       level,
       points,
       owner_staff_id
FROM customer;

-- -------------------------------------------------------------
-- 9. 智能检索统计表（记录检索行为，体现"智能功能读业务数据"）
-- -------------------------------------------------------------
CREATE TABLE search_log (
    log_id       INT AUTO_INCREMENT PRIMARY KEY,
    user_id      INT NOT NULL,
    target       VARCHAR(10) NOT NULL,
    CONSTRAINT ck_log_target CHECK (target IN ('pet','goods')),
    query_text   VARCHAR(255) NOT NULL,
    result_count INT NOT NULL DEFAULT 0,
    created_at   DATETIME DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_log_user FOREIGN KEY (user_id) REFERENCES staff_user(user_id)
) COMMENT='智能检索日志';
