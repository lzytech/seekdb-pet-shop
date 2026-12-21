-- =============================================================
-- 数据库层权限设计（权限不仅在界面控制，也在 SeekDB 账号层面落地）
--   pet_admin : 店长，pet_shop 全部权限（可增删改、可管员工）
--   pet_staff : 店员，只读业务数据 + 有限的写操作，完全没有任何 DELETE 权限
-- 执行： docker exec -i seekdb mysql -h127.0.0.1 -P2881 -uroot < sql/03_permissions.sql
-- =============================================================
CREATE USER IF NOT EXISTS 'pet_admin'@'%' IDENTIFIED BY 'Admin#2026';
GRANT ALL PRIVILEGES ON pet_shop.* TO 'pet_admin'@'%';

CREATE USER IF NOT EXISTS 'pet_staff'@'%' IDENTIFIED BY 'Staff#2026';

-- 只读业务数据
GRANT SELECT ON pet_shop.pet          TO 'pet_staff'@'%';
GRANT SELECT ON pet_shop.member_pet   TO 'pet_staff'@'%';
GRANT SELECT ON pet_shop.goods        TO 'pet_staff'@'%';
GRANT SELECT ON pet_shop.appointment  TO 'pet_staff'@'%';
GRANT SELECT ON pet_shop.orders       TO 'pet_staff'@'%';
GRANT SELECT ON pet_shop.order_item   TO 'pet_staff'@'%';
GRANT SELECT ON pet_shop.points_redemption TO 'pet_staff'@'%';
GRANT SELECT ON pet_shop.redeem_item  TO 'pet_staff'@'%';   -- 兑换目录只读
GRANT SELECT ON pet_shop.v_customer_public TO 'pet_staff'@'%';
GRANT SELECT ON pet_shop.pet_image    TO 'pet_staff'@'%';   -- 图像检索要读图片向量

-- 客户私有字段：店员只能读非隐私列，手机号只能通过脱敏视图看
GRANT SELECT (customer_id, name, points, owner_staff_id) ON pet_shop.customer TO 'pet_staff'@'%';

-- 员工表：只需读到登录校验所需的列
GRANT SELECT (user_id, username, password_hash, real_name, role) ON pet_shop.staff_user TO 'pet_staff'@'%';

-- 有限写操作：登记会员宠物、预约与状态流转、下单扣库存、新增客户、积分兑换、写检索日志
GRANT INSERT                ON pet_shop.member_pet       TO 'pet_staff'@'%';
GRANT INSERT                ON pet_shop.appointment      TO 'pet_staff'@'%';
GRANT UPDATE (status)       ON pet_shop.appointment      TO 'pet_staff'@'%';  -- 店员只能改预约状态
GRANT INSERT                ON pet_shop.orders           TO 'pet_staff'@'%';
GRANT UPDATE (status, points_earned) ON pet_shop.orders  TO 'pet_staff'@'%';
GRANT INSERT                ON pet_shop.order_item       TO 'pet_staff'@'%';
GRANT UPDATE (stock)        ON pet_shop.goods            TO 'pet_staff'@'%';
GRANT UPDATE (status)       ON pet_shop.pet              TO 'pet_staff'@'%';
GRANT UPDATE (points)       ON pet_shop.customer         TO 'pet_staff'@'%';
GRANT INSERT                ON pet_shop.customer         TO 'pet_staff'@'%';
GRANT INSERT                ON pet_shop.points_redemption TO 'pet_staff'@'%';
GRANT UPDATE (status, used_at) ON pet_shop.points_redemption TO 'pet_staff'@'%';  -- 店员只能核销服务券
GRANT UPDATE (stock)        ON pet_shop.redeem_item      TO 'pet_staff'@'%';        -- 兑换扣赠品库存
GRANT INSERT                ON pet_shop.search_log       TO 'pet_staff'@'%';

-- 注意：没有授予 DELETE，也没有授予对 pet/goods 的结构变更或价格修改权限
FLUSH PRIVILEGES;

SHOW GRANTS FOR 'pet_staff'@'%';
