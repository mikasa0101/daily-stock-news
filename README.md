# Market Daily Bot（A股 · 港股 · 美股 每日概况与异动机器人）

基于 **GitHub Actions** 免费云端托管，自动抓取 **美股 / 港股 / A股** 大盘概况、放量与涨跌幅异动、以及 **半导体 / AI / 存储** 领域核心资讯，每天定时推送到 **微信** 或 **邮箱**。

## 定时推送计划（北京时间，周一至周五）
- **08:30 早报 (`morning`)**：隔夜美股大盘（标普/纳指/费城半导体/金龙指数）、AI 与存储龙头（NVDA/TSM/AVGO/MU/NBIS 等）异动 + 隔夜资讯。
- **16:30 晚报 (`evening`)**：A股 + 港股收盘概况、腾讯 & 港股大模型公司（MiniMax `0100.HK` / 智谱 `2513.HK` / 中科闻歌 `1956.HK` 等）、A股半导体与存储龙头异动 + 当日资讯。

---

## 3 分钟云端部署教程（GitHub Actions）

### 第 1 步：上传代码到 GitHub
1. 在 GitHub 新建一个仓库（**私有 Private** 或公开均可，私有仓库每月有 2000 分钟免费额度，本项目每月仅消耗约 60 分钟）。
2. 将本项目推送到你的仓库：
   ```bash
   git init
   git add .
   git commit -m "init market daily bot"
   git branch -M main
   git remote add origin https://github.com/<你的用户名>/<仓库名>.git
   git push -u origin main
   ```

### 第 2 步：配置微信/邮件推送密钥（GitHub Secrets）
进入仓库页面 -> **Settings** -> **Secrets and variables** -> **Actions** -> 点击 **New repository secret**，按需添加以下任意一种或多种：

#### 方式 A：微信直接接收（推荐，三选一即可）
1. **Server酱（最简单）**：
   - 前往 [sct.ftqq.com](https://sct.ftqq.com/) 微信扫码登录，复制你的 `SendKey`。
   - 添加 Secret：`SERVERCHAN_SENDKEY` = 你的 SendKey。
2. **PushPlus（免费额度高）**：
   - 前往 [pushplus.plus](https://www.pushplus.plus/) 微信扫码登录，复制你的 `Token`。
   - 添加 Secret：`PUSHPLUS_TOKEN` = 你的 Token。
3. **企业微信群机器人（完全免费无条数限制，可在个人微信里接收）**：
   - 在企业微信群里添加机器人，复制 Webhook 地址。
   - 添加 Secret：`WECOM_WEBHOOK` = Webhook URL。

#### 方式 B：邮件接收（可与微信同时开启）
- `SMTP_HOST`：例如 QQ 邮箱填 `smtp.qq.com`，Gmail 填 `smtp.gmail.com`
- `SMTP_PORT`：`465`
- `SMTP_USER`：发件邮箱地址
- `SMTP_PASS`：邮箱授权码（非登录密码）
- `EMAIL_TO`：收件邮箱地址（不填默认发给自己）

#### 可选：开启 AI 核心速览（日报顶部自动提炼 180 字重点）
- `LLM_API_KEY`：DeepSeek / OpenAI / 兼容接口的 API Key
- `LLM_BASE_URL`：默认 `https://api.deepseek.com/v1`
- `LLM_MODEL`：默认 `deepseek-chat`

### 第 3 步：手动测试运行
1. 打开 GitHub 仓库的 **Actions** 标签页。
2. 左侧点击 **Daily Market & AI/Semi Briefing**。
3. 右侧点击 **Run workflow**，选择 `all`，点击绿色按钮运行，约 30 秒后微信/邮箱就会收到第一份测试日报！

---

## 自定义关注列表
随时修改根目录的 [`config.yaml`](config.yaml)，即可自由增删：
- 关注的个股代码与分类标签
- 异动阈值（默认涨跌幅 ≥ `3.0%` 或成交量 ≥ 20 日均量 `1.8x`）
- Google News RSS 与财联社快讯关键词
