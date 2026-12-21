# seekdb-pet-shop

> 数智系统综合应用实验 —— **基于 SeekDB 的智能宠物店管理系统**
> 选题三：宠物店业务管理 + SeekDB 语义/混合检索（含 RAG 式问答）

系统用 SeekDB 一套引擎同时承担三件事：**关系型业务数据（SQL + 事务）**、**向量语义检索（HNSW）**、**全文关键词检索（BM25）**。
智能检索不是独立演示脚本，而是直接读业务表：宠物/商品的 `description_vec` 与 `description` 就在业务表里，业务数据一改，检索数据同事务更新，天然无"双库不一致"问题。

---

## 1. 技术栈与版本（实机验证环境）

| 组件 | 版本 |
|---|---|
| Windows + WSL2 | Windows 11 / WSL 2.6 |
| Ubuntu | 24.04.5 LTS |
| Python | 3.12.3（venv） |
| SeekDB 服务端 | seekdb-v1.4.0.0（Docker 镜像 `oceanbase/seekdb`，MySQL 协议端口 2881） |
| pyseekdb | 1.4.0.post1（实验0 使用） |
| Embedding（文本） | BAAI/bge-small-zh-v1.5（512 维，L2 归一化） |
| Embedding（图像） | openai/clip-vit-base-patch32（CLIP ViT-B/32，512 维，transformers 5.27 + torch 2.16 CPU） |
| Web | Flask + PyMySQL |

---

## 2. 架构与数据流

```
                ┌──────────────────────────── SeekDB（单实例，端口 2881）────────────────────────────┐
                │  pet_shop 库                                                                          │
   Flask Web ──▶│  ├─ 业务表：staff_user / customer / pet / goods / appointment / orders / order_item  │
   (角色鉴权)   │  │            └─ pet、goods 同时带 description(TEXT) + description_vec(VECTOR(512))  │
                │  ├─ v_customer_public（脱敏视图）                                                     │
                │  └─ 索引：FULLTEXT(ngram) 全文索引、VECTOR INDEX(HNSW,L2)、组合 B+Tree 索引            │
                └──────────────────────────────────────────────────────────────────────────────────────┘
        ▲                                      ▲                                   ▲
        │ 业务 SQL / 事务                       │ BM25 召回                          │ 向量召回
   下单·扣库存·预约                       MATCH…AGAINST                      L2_DISTANCE…APPROXIMATE
                                              └────────── 一条 SQL 融合两路结果 ──────────┘
```

混合检索核心 SQL（`app/search.py`）：

```
向量分支（HNSW 近似 Top-K）  ─┐
                              ├─ LEFT JOIN 按主键合并 ─→ hybrid_score = 0.6×(1-dist/2) + 0.4×BM25归一化
BM25 分支（ngram 全文 Top-K） ─┘
```

`WHERE` 中的状态/物种/品类/价格条件同时下推到两个分支，实现"结构化过滤 + 语义检索"联合召回。

---

## 3. 环境配置（从零开始，逐步可复现）

### 3.1 系统与环境检查（对应实验0 步骤六~九）

```bash
wsl -l -v                       # 应显示 Ubuntu-24.04  VERSION 2
# 进入 Ubuntu 后
cat /etc/os-release             # VERSION_ID="24.04"
python3 --version               # Python 3.12.x
```

若缺 venv 组件（本次实机确实缺，报 `ensurepip is not available`）：

```bash
apt-get update && apt-get install -y python3.12-venv
```

### 3.2 启动 SeekDB 服务端

```bash
docker pull docker.m.daocloud.io/oceanbase/seekdb:latest   # 直连 Docker Hub 会超时，走国内镜像
bash scripts/start_seekdb.sh                               # 启动并等待 SQL 就绪
```

> WSL 空闲休眠后容器会停，重新打开终端先跑一次 `scripts/start_seekdb.sh` 即可，数据保留在容器卷内。

### 3.3 Python 环境

```bash
cd ~/seekdb-labs && mkdir -p pet-shop && cd pet-shop
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export HF_ENDPOINT=https://hf-mirror.com     # 首次会下载 BGE（约 95MB）与 CLIP（约 600MB）
```

> **不要安装 torchvision**：CPU 版 torch 与 torchvision 的 ABI 常常对不上（报
> `operator torchvision::nms does not exist`），而 CLIP 的图片预处理只用 PIL，
> 装上反而会让 `transformers` 导入失败。本项目刻意不依赖 torchvision。

实验0（pyseekdb 嵌入式 API）单独一个环境：

```bash
cd ~/seekdb-labs/lab0 && python3 -m venv .venv && source .venv/bin/activate
pip install "pyseekdb==1.4.0.post1"
python 00_check_env.py && python 01_seekdb_basics.py
```

### 3.4 初始化数据库

```bash
docker exec -i seekdb mysql -h127.0.0.1 -P2881 -uroot < sql/01_schema.sql
docker exec -i seekdb mysql --default-character-set=utf8mb4 -h127.0.0.1 -P2881 -uroot < sql/02_init_data.sql
docker exec -i seekdb mysql -h127.0.0.1 -P2881 -uroot pet_shop < sql/05_pet_image.sql
docker exec -i seekdb mysql --force -h127.0.0.1 -P2881 -uroot < sql/03_permissions.sql
python scripts/embed_sync.py          # 生成 12 只宠物 + 12 件商品的 512 维文本向量
python scripts/embed_images.py        # 生成 24 张门店宠物图片的 512 维 CLIP 向量
# 或者一条命令全做完： bash scripts/reset_db.sh
```

### 3.5 启动系统

```bash
bash scripts/run.sh -m app.webapp     # 等价于 python -m app.webapp
# 浏览器打开 http://127.0.0.1:5000
```

| 账号 | 密码 | 角色 | 能力 |
|---|---|---|---|
| admin | admin123 | 店长（管理员） | 全部权限：在售宠物/会员宠物/商品增删改、客户完整手机号、删客户、支付、积分兑换、统计 |
| staff01 | staff123 | 店员·李店员 | 只读业务数据、状态流转、登记会员宠物、建预约并推进预约状态、下单收款、新增客户、积分兑换；**无删除权、手机号脱敏** |
| staff02 | staff123 | 店员·王店员 | 同上；两名店员各自独立账号，预约"接待店员"与订单"开单店员"真实落库，可在"我的工作台"核对本人数据 |

---

## 4. 功能清单

### 4.1 数据库设计与实现（必做项对照）

| 要求 | 实现位置 |
|---|---|
| 需求分析、用户角色、业务流程 | `docs/数据库设计文档.md` 第 1 章 |
| ER 图、关系模式、主外键与约束 | `docs/数据库设计文档.md` 第 2~3 章（Mermaid ER 图 + 表结构） |
| ≥3 张实际关联业务表 + 建表 SQL | `sql/01_schema.sql`（9 张业务表 + 2 视图 + 日志表） |
| 增删改查、多表 JOIN、聚合统计 | `sql/04_demo_queries.sql`、`scripts/demo_queries.py` 第 1~4 项 |
| 索引设计与作用说明 | 下文第 6 节；`EXPLAIN` 可见 `idx_pet_species_price` 走 RANGE SCAN |
| 事务保障一致性 | 下单（扣库存）、支付（改状态+加积分 1 元=10 分）、预约（归属校验+查冲突后写入）、积分兑换（扣分+扣库存+写记录） |

### 4.2 完整业务应用

- 可交互 Web 界面（B/S）：概览、在售宠物、会员宠物、商品、客户、预约、订单、积分兑换、智能检索、以图搜宠物 **10 个页面**
- **在售宠物与会员宠物彻底分离**：`pet`（门店待售，有价格有状态）与 `member_pet`（客户自己的宠物，有主人）两张表；服务预约外键指向 `member_pet`，并校验"宠物属于该客户"，杜绝"把待售幼犬拿来预约美容"的语义错乱
- **会员与积分**：注册即会员、免费、无等级；收款 1 元 = 10 积分（写入 `orders.points_earned`）；**四档兑换**：500 分=一根猫条或一个罐头、1500 分=一个宠物玩具、3000 分=基础洗护 1 次、5000 分=驱虫服务 1 次。兑换品目录在 `redeem_item` 表独立备货；服务档兑换生成"待使用"服务券（`SVCxxxx`），到店核销为"已使用"；兑换在单事务内扣积分、扣赠品库存、写记录
- **编号连续**：业务主键由应用层在事务内 `MAX+1` 取号，新增客户是 7、订单是 7，不会跳成 1000001
- **用户身份与权限**：两级角色（店长 + 两名店员账号），且**两个角色使用两个不同的 SeekDB 账号**，权限在数据库层真实生效
  - `pet_admin`：`ALL PRIVILEGES ON pet_shop.*`
  - `pet_staff`：只有 SELECT + 少量 INSERT/UPDATE，**没有任何 DELETE**；预约表只授权 `UPDATE (status)`
  - 客户手机号：店员只读列级授权 + 脱敏视图 `v_customer_public`
- **异常处理**：非法输入、重复手机号（1062）、外键不存在（1452）、约束冲突（3819）、权限拒绝（1142）、库存不足、重复支付、预约时间冲突、人宠不一致、预约状态非法跳转、积分不足，全部给出中文提示并保证数据状态正确
- **服务端/数据库层校验**：`app/security.py:require()` + `app/services.py` 校验 + SeekDB 账号 GRANT 三重落地

### 4.3 SeekDB 智能功能

| 要求 | 实现 |
|---|---|
| **以图搜图（题目三核心，对应实验2）** | 上传猫/狗照片 → CLIP ViT-B/32 编码 512 维 → `pet_image.image_vec` HNSW 近似检索 → JOIN `pet` 带出品种/价格/在售状态，支持物种/状态/预算筛选。**12 张未入库照片实测 Top-1 命中 10/12、Top-3 命中 12/12** |
| 语义检索（结合实验1 的文本向量思路） | `hybrid_search()`：向量 + BM25 混合，一条 SQL |
| RAG 式问答 | `smart_answer()`：检索 Top-K 业务记录 → 用结构化字段（价格/状态/库存/描述）拼装可追溯答案，并列出 `pet#id / goods#id` 出处，不编造 |
| 必须读取并关联业务数据 | 向量与全文就建于 `pet` / `goods` / `pet_image` 业务表，检索结果直接带价格、状态、库存、品类 |
| 检索结果显示结构化业务信息 | 结果表展示 相似度/门店图片/编号/名称/物种·品种/月龄/价格/状态 或 品类·库存/价格/混合分/向量距离/BM25 |
| 业务数据变更后维护检索数据 | 新增/修改宠物、商品时，同一事务内重算文本向量；宠物图片由 `scripts/embed_images.py` 同步，删除宠物时 `ON DELETE CASCADE` 自动清理图片向量 |
| 私有数据遵守权限 | 店员检索与客户视图均走脱敏/受限账号，检索日志记录操作人 |


---

## 5. 目录结构

```
seekdb-pet-shop/
├── app/
│   ├── config.py        # 连接配置、混合检索权重、角色权限矩阵
│   ├── db.py            # 按角色取账号、事务封装、1142 权限异常翻译
│   ├── embedding.py     # BGE-small-zh-v1.5 封装（512 维，归一化）
│   ├── clip.py          # CLIP ViT-B/32 封装（图像 512 维向量，实验2）
│   ├── security.py      # PBKDF2 口令校验 + require() 权限校验
│   ├── search.py        # 混合检索 SQL（向量 + BM25 + 过滤 + 融合打分）+ 以图搜图 SQL
│   ├── services.py      # 业务服务：权限、校验、事务、异常翻译、智能问答、以图搜图
│   ├── webapp.py        # Flask 路由
│   └── templates/       # 8 个页面模板（含以图搜宠物）
├── assets/
│   ├── pets/            # 门店宠物图片 24 张（12 只宠物 × 2 角度），入库
│   └── queries/         # 顾客实拍 12 张，仅用于验收演示，不入库
├── sql/
│   ├── 01_schema.sql    # 建表 + 全文索引 + 向量索引 + 脱敏视图
│   ├── 02_init_data.sql # 演示数据（3 员工 / 6 客户 / 12 在售宠物 / 7 会员宠物 / 12 商品 / 6 订单 / 5 预约 / 1 兑换）
│   ├── 03_permissions.sql # 数据库账号与 GRANT
│   ├── 04_demo_queries.sql # JOIN / 聚合 / EXPLAIN / 事务回滚演示
│   └── 05_pet_image.sql # 宠物图片表 + 图像向量 HNSW 索引
├── scripts/
│   ├── start_seekdb.sh  # 启动容器并等待就绪
│   ├── run.sh           # 确保 SeekDB 就绪后运行任意 Python 脚本
│   ├── reset_db.sh      # 一键重置演示数据 + 重算文本/图像向量
│   ├── embed_sync.py    # 文本向量同步（--rebuild 全量重建）
│   ├── embed_images.py  # 图像向量同步（CLIP，--rebuild 全量重算）
│   ├── demo_queries.py  # 11 项命令行演示（验收可直接跑）
│   └── demo_image_search.py # 以图搜宠物演示（12 张照片 + 筛选 + 异常）
├── lab0/                # 实验0：环境检查 + pyseekdb 基础操作
├── tests/
│   ├── test_web.py      # 65 项 Web 集成测试（业务/权限/异常/编号/积分/预约状态机）
│   └── test_image_search.py # 15 项以图搜图测试
└── docs/                # 数据库设计、系统功能、测试用例、以图搜宠物说明
```

---

## 6. 索引设计与作用

| 表 | 索引 | 类型 | 作用 |
|---|---|---|---|
| pet | `vidx_pet_vec(description_vec)` | HNSW (L2) | 语义检索近似最近邻，避免全表扫描；`ORDER BY L2_DISTANCE(...) APPROXIMATE` 触发 |
| pet | `ft_pet_desc(description)` | FULLTEXT (ngram) | 中文关键词召回，`MATCH…AGAINST` 返回 BM25 相关性分数 |
| pet | `idx_pet_species_price(species, price)` | B+Tree 组合 | 支撑"某物种 + 价格区间"过滤，EXPLAIN 显示 RANGE SCAN |
| pet | `idx_pet_status(status)` | B+Tree | 支撑"在售/已预订/已售出"筛选，结合上表做覆盖过滤 |
| goods | `vidx_goods_vec` / `ft_goods_desc` | HNSW / FULLTEXT | 商品语义 + 关键词检索（如"化毛 高蛋白猫粮"） |
| goods | `idx_goods_category`、`idx_goods_status` | B+Tree | 品类筛选、在售过滤 |
| customer | `uk_customer_phone(phone)` | 唯一 | 防止重复登记客户（1062 异常来源） |
| orders | `idx_order_created`、`idx_order_status` | B+Tree | 按时间/状态查订单与统计 |
| appointment | `idx_appt_time`、`idx_appt_status` | B+Tree | 预约日历与冲突检查 |
| order_item | `uk_order_goods(order_id, goods_id)` | 唯一 | 同一订单不重复记同一商品 |
| pet_image | `vidx_image_vec(image_vec)` | HNSW (L2) | **以图搜图的近似最近邻**，上传照片后按 `L2_DISTANCE` 取候选 |
| pet_image | `uk_image_file(pet_id, file_name)` | 唯一 | 同一宠物的同一张图片不重复入库（向量同步幂等） |
| pet_image | `fk_image_pet(pet_id)` | 外键 | 删除宠物级联清理图片记录，避免检索到"已不存在的宠物" |
| pet | `idx_pet_size(size)` | B+Tree | "大型/中型/小型"体型筛选，也支撑关键词"大型犬" |
| member_pet | `idx_mpet_customer(customer_id)` | B+Tree | 查某位会员名下全部宠物（预约前置校验） |
| appointment | `idx_appt_mpet_time(member_pet_id, appt_time)` | B+Tree | 同一会员宠物时间冲突检测 |
| points_redemption | `idx_red_customer(customer_id)`、`idx_red_status(status)` | B+Tree | 会员兑换历史、待核销服务券 |
| redeem_item | `idx_ritem_cost(cost_points)` | B+Tree | 按档位查兑换品目录 |


---

## 7. 验收演示路径（5 分钟版）

```bash
# 0. 如果数据被测试写脏了，一键重置（重建表 + 灌种子数据 + 重算文本/图像向量）
bash scripts/reset_db.sh

# 1. 命令行一次性跑完 11 项（JOIN、聚合、混合检索、问答、权限、隐私、事务、执行计划）
bash scripts/run.sh scripts/demo_queries.py

# 2. 以图搜宠物（题目三核心功能）
bash scripts/run.sh scripts/demo_image_search.py

# 3. Web 全流程（浏览器打开 http://127.0.0.1:5000）
#    admin 登录 → 在售宠物页搜"大型犬"（金毛/拉布拉多/边牧/田园犬，无柯基）
#    → 会员宠物页看客户自己的 7 只 → 客户页看累计消费/获得积分/已兑换/可用积分/可兑次数（四处数字互相对得上）
#    → 预约页把"待确认"改为"已确认" → 订单页看"共 6 条"全部订单
#    → 积分兑换页给陈小雨兑 1 包猫条（积分 -500、猫条库存 -1）
#    → 智能检索"不掉毛的小型犬" → 「以图搜宠物」上传 assets/queries/q_corgi.jpg（Top1 豆豆·柯基）
#    → 退出，换 staff01/staff02 登录，看"我的工作台"两人数据不同

# 4. 自动化测试
bash scripts/run.sh tests/test_web.py            # 65 项
bash scripts/run.sh tests/test_image_search.py   # 15 项
```

---

## 8. 演示截图与运行证据

`docs/screenshots/`：
`01_经营概览.png`（KPI + 我的工作台）、`02_在售宠物_大型犬筛选.png`（搜"大型犬"只剩 4 只犬，无猫无柯基）、`03_会员宠物.png`、`04_客户积分.png`、`05_预约状态机.png`（行内状态下拉）、`06_订单全部.png`（共 6 条不截断）、`07_积分兑换.png`、`08_以图搜图_柯基结果.png`（Top1 豆豆·柯基 0.8290）、`09_混合检索结果.png`、`10_智能问答.png`、`11_店员客户脱敏.png`、`12_订单明细.png`
`docs/evidence/`：`lab0_output.txt`（实验0 环境检查 + pyseekdb 基础操作）、`demo_queries_output.txt`、`test_web_output.txt`（**65 项全通过**）、`image_search_output.txt`（以图搜宠物 12 张照片 + 筛选 + 异常）、`test_image_search_output.txt`（**15 项全通过**）

## 9. 实机踩坑记录（写进报告更有说服力）

1. **Docker Hub 直连超时**：改用 `docker.m.daocloud.io` 镜像源拉取 SeekDB 镜像。
2. **WSL 缺 `python3.12-venv`**：`apt install python3.12-venv` 后重建 venv。
3. **中文 ENUM 列 + 索引，等值比较报 `ERROR 1210 Invalid argument`**：本版本 SeekDB 的已知限制，改用 `VARCHAR + CHECK(...IN...)` 后一切正常。
4. **向量索引为空时查询报 1210**：`hybrid_search()` 捕获该错误自动降级为纯 BM25，保证系统可用。
5. **`SELECT ... FOR UPDATE` 对受限账号报 1142**：改用"`UPDATE ... WHERE stock >= qty` 条件原子扣减 + 影响行数判断"，既避开额外授权又天然防超卖。
6. **`cte`（WITH）中不能使用 `APPROXIMATE` 排序**：改为派生表（子查询）写法（以图搜图同样是这个写法）。
7. **容器随 WSL 休眠停止**：`--restart unless-stopped` + `scripts/start_seekdb.sh` 显式就绪探测。
8. **torchvision 与 torch 的 ABI 对不上**（`operator torchvision::nms does not exist`）：CPU 版 torch 2.16 配不到对应 torchvision，CLIP 图像预处理只需 PIL，直接不装 torchvision 即可正常跑通（`app/clip.py` 已说明）。
9. **transformers 5.x 的 `get_image_features()` 返回对象而非张量**：改为显式走 `vision_model(...).pooler_output` + `visual_projection`，版本兼容且口径明确。
10. **`git push` 报 `GnuTLS recv error (-110)`**：WSL 里 git 走 HTTP/2 会被中途掐断，加 `git -c http.version=HTTP/1.1` 后恢复正常。

---

## 10. 参考资料

- SeekDB 官方仓库：<https://github.com/oceanbase/seekdb>
- SeekDB 官网：<https://www.seekdb.ai/zh-CN>
- pyseekdb：<https://github.com/oceanbase/pyseekdb>
- BGE 向量模型：<https://huggingface.co/BAAI/bge-small-zh-v1.5>
