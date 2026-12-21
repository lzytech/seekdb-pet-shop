-- =============================================================
-- 基于 SeekDB 的智能宠物店管理系统 —— 建表脚本（v2）
-- 执行方式：
--   docker exec -i seekdb mysql -h127.0.0.1 -P2881 -uroot < sql/01_schema.sql
-- 设计要点：
--   1) 「在售宠物 pet」与「会员宠物 member_pet」彻底分离：
--      pet  = 门店用于出售的商品化活体，状态 在售/已预订/已售出；
--      member_pet = 客户自己养的宠物（有主人），只有它能做洗澡/美容/寄养等服务预约。
--   2) 会员制度统一：不设金卡/银卡等级，会员卡免费办理；
--      消费 1 元累计 10 积分，500 积分可兑换 1 包猫条（规则见 config.py）。
--   3) 主键统一由应用层取号（MAX+1），保证业务编号连续可读（客户 1..N、订单 1..N）。
--   4) 业务表使用关系模式（主键/外键/CHECK 约束），向量列与业务字段同表，
--      避免"业务库 / 向量库"双写不一致。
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
-- 2. 客户表（统一会员制，无等级分类；手机号属私有数据）
-- -------------------------------------------------------------
CREATE TABLE customer (
    customer_id    INT PRIMARY KEY           COMMENT '业务编号，由应用层取号保证连续',
    name           VARCHAR(50) NOT NULL,
    phone          VARCHAR(20) NOT NULL COMMENT '私有数据，店员只可见脱敏视图',
    points         INT NOT NULL DEFAULT 0    COMMENT '积分：已支付金额 × 10',
    owner_staff_id INT COMMENT '客户归属店员，用于数据隔离演示',
    created_at     DATETIME DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_customer_staff FOREIGN KEY (owner_staff_id) REFERENCES staff_user(user_id),
    UNIQUE KEY uk_customer_phone (phone),
    CONSTRAINT ck_customer_points CHECK (points >= 0)
) COMMENT='客户（全体会员，办卡免费）';

-- -------------------------------------------------------------
-- 3. 在售宠物表（门店商品化活体 + 智能检索载体）
-- -------------------------------------------------------------
CREATE TABLE pet (
    pet_id          INT PRIMARY KEY,
    name            VARCHAR(50)  NOT NULL,
    species         VARCHAR(10) NOT NULL,
    CONSTRAINT ck_pet_species CHECK (species IN ('犬','猫','其他')),
    breed           VARCHAR(50)  NOT NULL,
    size            VARCHAR(6)  NOT NULL DEFAULT '中型' COMMENT '体型：小型/中型/大型',
    CONSTRAINT ck_pet_size CHECK (size IN ('小型','中型','大型')),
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
    KEY idx_pet_species_price (species, price),
    KEY idx_pet_size (size)
) COMMENT='在售宠物（门店出售）';

-- -------------------------------------------------------------
-- 4. 会员宠物表（客户自己养的宠物，服务预约的对象）
--    与 pet 分离：这里是"有主人的宠物"，不参与售卖
-- -------------------------------------------------------------
CREATE TABLE member_pet (
    member_pet_id INT PRIMARY KEY,
    customer_id   INT NOT NULL,
    name          VARCHAR(50) NOT NULL,
    species       VARCHAR(10) NOT NULL,
    CONSTRAINT ck_mpet_species CHECK (species IN ('犬','猫','其他')),
    breed         VARCHAR(50) NOT NULL,
    size          VARCHAR(6) NOT NULL DEFAULT '中型',
    CONSTRAINT ck_mpet_size CHECK (size IN ('小型','中型','大型')),
    age_month     INT,
    gender        VARCHAR(4) NOT NULL DEFAULT '公',
    CONSTRAINT ck_mpet_gender CHECK (gender IN ('公','母')),
    note          VARCHAR(255) COMMENT '疫苗/过敏/性格等备注',
    created_at    DATETIME DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_mpet_customer FOREIGN KEY (customer_id) REFERENCES customer(customer_id),
    KEY idx_mpet_customer (customer_id),
    UNIQUE KEY uk_mpet (customer_id, name)
) COMMENT='会员宠物档案（有主人，接受到店服务）';

-- -------------------------------------------------------------
-- 5. 商品表
-- -------------------------------------------------------------
CREATE TABLE goods (
    goods_id        INT PRIMARY KEY,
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
-- 6. 服务预约表（只能预约会员宠物）
-- -------------------------------------------------------------
CREATE TABLE appointment (
    appt_id       INT PRIMARY KEY,
    customer_id   INT NOT NULL,
    member_pet_id INT NOT NULL,
    staff_id      INT NOT NULL,
    service_type  VARCHAR(10) NOT NULL,
    CONSTRAINT ck_appt_service CHECK (service_type IN ('洗澡','美容','寄养','疫苗','体检')),
    appt_time     DATETIME NOT NULL,
    status        VARCHAR(10) NOT NULL DEFAULT '待确认',
    CONSTRAINT ck_appt_status CHECK (status IN ('待确认','已确认','已完成','已取消')),
    note          VARCHAR(255),
    created_at    DATETIME DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_appt_customer FOREIGN KEY (customer_id)   REFERENCES customer(customer_id),
    CONSTRAINT fk_appt_mpet     FOREIGN KEY (member_pet_id) REFERENCES member_pet(member_pet_id),
    CONSTRAINT fk_appt_staff    FOREIGN KEY (staff_id)      REFERENCES staff_user(user_id),
    KEY idx_appt_time (appt_time),
    KEY idx_appt_status (status),
    KEY idx_appt_mpet_time (member_pet_id, appt_time)
) COMMENT='到店服务预约（对象是会员宠物）';

-- -------------------------------------------------------------
-- 7. 订单主表
-- -------------------------------------------------------------
CREATE TABLE orders (
    order_id     INT PRIMARY KEY COMMENT '订单编号，应用层取号保证连续',
    customer_id  INT NOT NULL,
    staff_id     INT NOT NULL,
    total_amount DECIMAL(10,2) NOT NULL DEFAULT 0.00,
    points_earned INT NOT NULL DEFAULT 0 COMMENT '本单产生的积分（支付时写入，实付×10）',
    status       VARCHAR(10) NOT NULL DEFAULT '待支付',
    CONSTRAINT ck_order_status CHECK (status IN ('待支付','已支付','已取消')),
    created_at   DATETIME DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_order_customer FOREIGN KEY (customer_id) REFERENCES customer(customer_id),
    CONSTRAINT fk_order_staff    FOREIGN KEY (staff_id)    REFERENCES staff_user(user_id),
    KEY idx_order_created (created_at),
    KEY idx_order_status (status)
) COMMENT='订单主表';

-- -------------------------------------------------------------
-- 8. 订单明细表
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
-- 9. 积分兑换品目录（四档：500 / 1500 / 3000 / 5000）
--    赠品与售卖商品分开备货，不占用 goods.stock，避免"赠品把售卖库存吃掉"
-- -------------------------------------------------------------
CREATE TABLE redeem_item (
    redeem_id   INT PRIMARY KEY,
    name        VARCHAR(60)  NOT NULL,
    cost_points INT          NOT NULL,
    item_type   VARCHAR(10)  NOT NULL COMMENT '实物 / 服务',
    stock       INT          NULL     COMMENT '实物库存；服务类为 NULL 表示不限量',
    status      VARCHAR(10)  NOT NULL DEFAULT '上架',
    note        VARCHAR(120) NULL,
    CONSTRAINT ck_ritem_cost   CHECK (cost_points > 0),
    CONSTRAINT ck_ritem_type   CHECK (item_type IN ('实物','服务')),
    CONSTRAINT ck_ritem_status CHECK (status IN ('上架','下架')),
    CONSTRAINT ck_ritem_stock  CHECK (stock IS NULL OR stock >= 0),
    KEY idx_ritem_cost (cost_points)
) COMMENT='积分兑换品目录';

-- -------------------------------------------------------------
-- 10. 积分兑换记录表（实物当场发放；服务兑换成"待使用"服务券，到店核销）
-- -------------------------------------------------------------
CREATE TABLE points_redemption (
    redemption_id INT AUTO_INCREMENT PRIMARY KEY,
    customer_id   INT NOT NULL,
    redeem_id     INT NOT NULL,
    item_name     VARCHAR(60) NOT NULL COMMENT '兑换时的名称快照',
    item_type     VARCHAR(10) NOT NULL COMMENT '实物 / 服务',
    qty           INT NOT NULL DEFAULT 1,
    points_cost   INT NOT NULL,
    status        VARCHAR(10) NOT NULL COMMENT '已发放 / 待使用 / 已使用',
    voucher_no    VARCHAR(20) NULL COMMENT '服务券号，实物为空',
    staff_id      INT NOT NULL,
    used_at       DATETIME NULL,
    created_at    DATETIME DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_red_customer FOREIGN KEY (customer_id) REFERENCES customer(customer_id),
    CONSTRAINT fk_red_item     FOREIGN KEY (redeem_id)   REFERENCES redeem_item(redeem_id),
    CONSTRAINT fk_red_staff    FOREIGN KEY (staff_id)    REFERENCES staff_user(user_id),
    CONSTRAINT ck_red_cost     CHECK (points_cost > 0),
    CONSTRAINT ck_red_qty      CHECK (qty > 0),
    CONSTRAINT ck_red_type     CHECK (item_type IN ('实物','服务')),
    CONSTRAINT ck_red_status   CHECK (status IN ('已发放','待使用','已使用')),
    KEY idx_red_customer (customer_id),
    KEY idx_red_status (status)
) COMMENT='积分兑换记录';

-- -------------------------------------------------------------
-- 11. 店员可见的客户脱敏视图（私有数据隔离 + 积分/消费核对）
-- -------------------------------------------------------------
CREATE VIEW v_customer_public AS
SELECT c.customer_id,
       c.name,
       CONCAT(LEFT(c.phone, 3), '****', RIGHT(c.phone, 4)) AS phone_masked,
       c.points,
       COALESCE(s.spent, 0)  AS total_spent,         -- 累计已支付金额
       FLOOR(COALESCE(s.spent, 0) * 10) AS points_earned,            -- 累计获得积分 = 消费×10
       FLOOR(COALESCE(s.spent, 0) * 10) - c.points AS points_redeemed, -- 已兑换积分（两者相减）
       FLOOR(c.points / 500) AS redeemable,          -- 还能兑换几次最低档（500 分）
       c.owner_staff_id
FROM customer c
LEFT JOIN (
    SELECT customer_id, SUM(total_amount) AS spent
    FROM orders WHERE status = '已支付' GROUP BY customer_id
) s ON s.customer_id = c.customer_id;

-- -------------------------------------------------------------
-- 12. 智能检索统计表（体现"智能功能读业务数据"）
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
