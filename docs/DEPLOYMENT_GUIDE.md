# UCCA Beginner-Friendly Docker & Deployment Guide (中文 + English)

这份指南专门为**不熟悉 Docker 和服务器运维的研究者/开发者**编写，先用大白话讲清楚 Docker 到底在做什么，再给出一步步的启动与部署命令。

---

## 一、什么是 Docker？（大白话版）

平时自己手动装一个生信网站非常痛苦，因为要分别装：
- **PostgreSQL 数据库**（存用户、实验记录、Checkpoint、报告元数据）
- **Redis 队列**（给耗时的生信分析排队）
- **Python 3.12 + Scanpy/SciPy/FastAPI 后端**（真正做数据分析）
- **Node.js 22 + Next.js 前端**（浏览器里看到的漂亮界面）

如果直接在电脑上一个个装，Windows 和 Mac 经常出现版本冲突、依赖报错。

**Docker 就像“标准化集装箱”**：
- 每个 `Dockerfile` 是一份“装箱说明书”，告诉电脑把哪一版 Python/Node 和代码装进一个干净隔离的箱子（**容器 Container**）。
- `docker-compose.yml` 是一份“总调度表”，用**一条命令**同时把 **前端、后端、后台计算 Worker、PostgreSQL 数据库、Redis** 这 5 个箱子一起启动，并自动把它们之间的内部网络连接好！
- **数据安全**：你的数据库数据和上传的原始文件保存在专门的 **Volume（持久化数据卷）**里，重启或升级容器都不会丢数据。

```mermaid
flowchart LR
    USER["你的浏览器<br/>http://localhost:3000"] --> FE["容器 1: frontend<br/>Next.js 网站界面 (:3000)"]
    FE --> BE["容器 2: backend<br/>FastAPI 接口服务 (:8000)"]
    BE --> PG["容器 3: postgres<br/>PostgreSQL 数据库 (:5432)"]
    BE --> RD["容器 4: redis<br/>任务队列 (:6379)"]
    RD --> WK["容器 5: worker<br/>Celery 生信计算引擎"]
    BE --> VOL[("本地持久化卷<br/>原始数据 & 数据库文件")]
    WK --> VOL
    PG --> VOL
```

---

## 二、在你自己电脑上启动 UCCA（仅需 4 步，约 5–10 分钟）

### 第 1 步：安装 Docker Desktop（只需做一次）
- 访问 [Docker Desktop 官网](https://www.docker.com/products/docker-desktop/)，下载适合你电脑（Windows / macOS）的安装包，像安装普通软件一样点下一步装完。
- 装完后**打开 Docker Desktop**，等左下角状态变成绿色（Engine running）。

### 第 2 步：下载 UCCA 代码
打开终端（macOS 用 `Terminal`，Windows 用 `PowerShell`），运行：
```bash
git clone https://github.com/tschui6-c/universal-cell-comparison-agent-selfhosted.git
cd universal-cell-comparison-agent-selfhosted
```
*(或者直接在 GitHub 页面点绿色的 `Code` → `Download ZIP`，解压后在该文件夹打开终端。)*

### 第 3 步：创建配置文件 `.env`
```bash
cp .env.example .env
```
*(Windows PowerShell 可执行 `Copy-Item .env.example .env`；本地体验无需修改任何内容即可直接运行。)*

### 第 4 步：一条命令启动整套系统
```bash
docker compose up --build
```
- 首次运行会自动下载基础镜像并构建前后端（约 2–5 分钟），后续启动只需几秒。
- 看到后端提示 `Uvicorn running` 且前端提示 `Ready` 后，在浏览器打开：
  - **科研用户工作台**：`http://localhost:3000`
  - **API 交互文档（Swagger）**：`http://localhost:8000/docs`
  - **开发者监控面板**：`http://localhost:3000/developer`
- 默认本地种子账号（仅用于开发环境，生产环境请务必修改）：
  - 科研用户：`researcher@ucca.local` / `ResearcherPass123!`
  - 开发者账号：`developer@ucca.local` / `DeveloperPass123!`
- 停止运行：按 `Ctrl + C`，然后执行 `docker compose down`（数据会保留）。

---

## 三、部署到公网云服务器 / 实验室服务器（生产环境）

如果想让团队成员或外部用户通过公网 HTTPS 网址访问：

### 1. 服务器最低推荐配置
- Ubuntu 22.04 / 24.04 Linux 服务器
- 4 vCPU、8–16 GB RAM（运行 Scanpy 单细胞分析建议 ≥ 8 GB RAM）、≥ 50 GB SSD
- 已安装 Docker Engine 与 Docker Compose 插件

### 2. 生产安全检查清单（部署前必做）
1. 修改 `.env` 中所有默认密钥与密码：
   - `JWT_SECRET_KEY`（至少 32 字节随机字符串，可用 `openssl rand -hex 32` 生成）
   - `ENCRYPTION_MASTER_KEY`（Fernet 密钥，可用 `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` 生成）
   - `POSTGRES_PASSWORD`（高强度随机密码）
   - `SEED_DEMO_USERS=false`（生产关闭默认演示密码）
2. 配置 HTTPS 反向代理（仓库已提供 `docker/Caddyfile.example`，填写你的域名后自动申请免费 Let's Encrypt HTTPS 证书）。
3. 防火墙只开放 `80`、`443`（不要把 PostgreSQL `5432` 和 Redis `6379` 暴露到公网！）。
4. 按需配置外部 S3/MinIO 对象存储与备份脚本（`pg_dump` 每日备份）。

### 3. 启动生产编排
```bash
docker compose -f docker-compose.yml -f docker/docker-compose.prod.yml up -d --build
```

### 4. 数据库迁移与健康检查
```bash
# 手动执行数据库迁移（后端启动脚本也会自动检查）
docker compose exec backend alembic upgrade head

# 检查后端健康状态
curl http://localhost:8000/health
```

### 5. 未来接入外部云 GPU（Pending External Configuration）
当你确认 USD 100 云 GPU 平台（如 RunPod / Lambda / Modal / AWS / GCP GPU VM）后，只需在 `.env` 填入：
```env
GPU_CLOUD_ENABLED=true
GPU_CLOUD_PROVIDER=<provider_name>
GPU_CLOUD_ENDPOINT=<api_or_ssh_endpoint>
GPU_CLOUD_API_KEY=<secret_key>
GPU_CLOUD_BUDGET_USD=100.0
```
Execution Router 会自动激活 `CloudGPUProvider`，无需重写 Agent 代码。
