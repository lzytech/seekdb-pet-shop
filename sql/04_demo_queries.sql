-- =============================================================
-- 关键业务查询示例（现场验收演示用）
-- 执行： docker exec -i seekdb mysql -t --default-character-set=utf8mb4 \
--          -h127.0.0.1 -P2881 -uroot pet_shop < sql/04_demo_queries.sql
-- =============================================================

-- 1) 多表 JOIN：订单明细（订单 + 订单项 + 商品 + 客户 + 员工）
SELECT o.order_id, c.name AS 客户, s.real_name AS 开单店员,
       g.name AS 商品, i.qty AS 数量, i.unit_price AS 单价,
       ROUND(i.qty * i.unit_price, 2) AS 小计
FROM orders o
JOIN customer c    ON c.customer_id = o.customer_id
JOIN staff_user s  ON s.user_id     = o.staff_id
JOIN order_item i  ON i.order_id    = o.order_id
JOIN goods g       ON g.goods_id    = i.goods_id
ORDER BY o.order_id, g.goods_id;

-- 2) 聚合统计：各品类已支付销售额
SELECT g.category AS 品类, SUM(i.qty) AS 销量, ROUND(SUM(i.qty * i.unit_price), 2) AS 销售额
FROM order_item i
JOIN goods g  ON g.goods_id = i.goods_id
JOIN orders o ON o.order_id = i.order_id
WHERE o.status = '已支付'
GROUP BY g.category
ORDER BY 销售额 DESC;

-- 3) 聚合统计：客户消费排行（含 HAVING）
SELECT c.name AS 客户, c.level AS 等级, COUNT(o.order_id) AS 订单数,
       ROUND(SUM(o.total_amount), 2) AS 消费金额
FROM customer c
JOIN orders o ON o.customer_id = c.customer_id
WHERE o.status = '已支付'
GROUP BY c.customer_id, c.name, c.level
HAVING SUM(o.total_amount) > 100
ORDER BY 消费金额 DESC;

-- 4) 预约 + 宠物 + 客户 三表关联，按时间排序
SELECT a.appt_time, c.name AS 客户, p.name AS 宠物, p.breed AS 品种,
       a.service_type AS 服务, a.status AS 状态, s.real_name AS 接待店员
FROM appointment a
JOIN customer c   ON c.customer_id = a.customer_id
JOIN pet p        ON p.pet_id      = a.pet_id
JOIN staff_user s ON s.user_id     = a.staff_id
ORDER BY a.appt_time;

-- 5) 索引效果验证
--    idx_pet_status(species,price) 支撑"在售且价格区间"的过滤
EXPLAIN SELECT pet_id, name, price FROM pet WHERE status='在售' AND species='猫' AND price < 5000;
--    向量索引 vidx_pet_vec 支撑 HNSW 近似检索（无需全表扫描）
EXPLAIN SELECT pet_id FROM pet ORDER BY L2_DISTANCE(description_vec, (SELECT description_vec FROM pet WHERE pet_id=1)) APPROXIMATE LIMIT 5;

-- 6) 事务与一致性：库存不足时整体回滚
START TRANSACTION;
UPDATE goods SET stock = stock - 5 WHERE goods_id = 1;   -- 正常扣减
UPDATE goods SET stock = stock - 9999 WHERE goods_id = 2; -- 明知不足，演示回滚
ROLLBACK;
SELECT goods_id, name, stock FROM goods WHERE goods_id IN (1, 2);
