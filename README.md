# GPU Deck · 多显卡服务器监控与调度平台 (v3.1)

面向科研实验室与算法团队的轻量级多 GPU 服务器管理平台：默认**明亮小清新图表大屏**（支持深色模式切换），集只读监控、格子状双视图显卡日历、零配置 Coding Agent 接入中心（`SKILL.md` 对话式接管 + MCP + CLI + REST）、训练日志实时追踪与 Loss 曲线解析、`tmux` 工作台、全维硬件体检、磁盘空间治理、课题组公告/维护窗口及跨机安全开号于一体。

- 无需额外数据库或 Prometheus/Grafana 运维负担：后端采用 **FastAPI + SQLite (WAL)**，计算节点仅需部署一个零第三方依赖的只读 Python 采集脚本（`observer-collect`）。
- 默认通过 nginx 暴露**自定义非标准 HTTPS 端口**（如 `8443` 或任意 `1024–65535` 端口，可通过 `--https-port` 指定），不占用 80/443，减少端口扫描暴露面。
- 首次启动无用户时自动创建初始管理员并打印随机密码（也可通过 `GPUPANEL_ADMIN_USER` / `GPUPANEL_ADMIN_PASSWORD` 指定，登录后请立即改密）。

---

## 核心功能一览

- **明亮图表总览、任务算力榜与自由监控对比（`/`、`/processes`、`/compare`）**：
  - 空卡环形分布、节点算力/显存对比柱图、集群趋势折线、温功散点图、GPU 矩阵视图、跨主机多卡同屏对比曲线、闲卡浏览器桌面提醒雷达。
  - 顶栏实时告警铃铛支持**点开即自动标为已读消红点**及单条/全部暂时忽略（异常恢复后再次发生时自动重新提醒）。
- **格子状双视图显卡使用日历（`/calendar`）**：
  - **预约与占用日历（全员 & Coding Agent 可见/可用）**：提供 **月历格子（7列 周一~周日 + 右侧当日 24h 占用进度条详情面板）**、**周时段格子（7天 × 4小时时段网格）** 与 **预约清单** 三种视图，直观展示哪天哪个时段哪张卡被占以及维护窗口，支持快捷点击格子预约、拼卡、延长时间与提前释放。
  - **历史用卡日历 & 算力周月报（仅管理员可见）**：提供 **历史用卡月历热力格子**、成员 GPU·小时排行、每日算力趋势、7×24 忙闲热力图与 CSV 导出。
- **Coding Agent 新手极简接入中心（`/agent`）**：
  - **零配置新手模式（推荐）**：网页一键下载自动内置当前平台地址的 [`SKILL.md`](agent-tools/SKILL.md) 并直接发给 **Claude Code / Codex / Cursor / Antigravity**——Agent 会自行下载零依赖客户端脚本、**主动向用户询问一次 GPU Deck 账号密码完成登录**，之后自动处理一切。
  - **5 条强制铁律（写入 `SKILL.md` + MCP Instructions + 后端强校验）**：
    1. 必看并向用户转述课题组公告与维护窗口（维护节点后端 `tmux/launch` 返回 `409` 硬拦截）；
    2. 必查空闲推荐与日历预约，严禁盲目抢卡；
    3. 跑任何 GPU 任务前必须先在日历预约贴上用途与预计时长标签；
    4. 携带有效 `reservation_id` 通过 `tmux` 启动（自动注入 `CUDA_VISIBLE_DEVICES`），支持 `tmux-status` / `log-tail` 巡检与超时续期；
    5. 任务正常结束、OOM 报错或中止后必须立刻调用 `release` 释放预约标签。
  - 同时支持个人免密令牌 **PAT（`gp_pat_...`）**、零依赖 **MCP Server（`agent-tools/gpudeck_mcp.py`）**、**CLI（`agent-tools/gpudeck_cli.py`）** 与在线试跑 `/api/agent/brief`。
- **训练日志实时追踪、`tmux` 工作台与多盘/Root 文件管理（`/files`、`/terminal`）**：
  - 文件管理自动识别用户在各挂载盘上的专属目录（如 `/home/<user>`、`/mnt/disk1/<user>`、`/mnt/disk2/<user>`），普通用户仍严格隔离在本人目录内；若目标服务器账号**自动检测到具备 `root` 或 `sudo` 权限**，则自动解锁**全盘自由浏览与切换**（提供 `/mnt/disk1`、`/mnt/disk2`、`/home`、`/` 等快捷切换与任意路径回车直达，同时禁止删除系统关键根目录）。
  - 文件页针对 `.log / .txt / .out` 提供「实时追踪」弹窗（WebSocket 流式 `tail -f`），自动正则解析 `loss` / `step` / `epoch` / `lr` 并实时绘制 Loss 迷你折线图；进程页工作目录与磁盘治理页大目录一键精准直达对应目录。
  - 终端页内置可折叠 `tmux` 工作台抽屉，支持一键新建会话向导（自动拼装 `CUDA_VISIBLE_DEVICES`）、无侵入截屏预览、Attach/Detach/Kill、常用快捷键发送与 SSH 端口转发命令生成（TensorBoard / Jupyter / Visdom）。
- **全维硬件体检中心（`/health`）**：`observer-collect`（Schema v2）覆盖 GPU 掉卡检测（`expected_gpu_count`）、PCIe 速率/通道降级、限频、ECC 不可纠错、驱动版本、内核 `dmesg`（NVIDIA Xid / MCE / OOM / 磁盘 I/O 错误）、CPU 温度、内存 EDAC、只读挂载与硬盘 `smartctl` SMART 磨损体检，自动生成集群健康评分。
- **磁盘空间治理助手（`/storage`）**：各节点挂载点水位条、成员跨机存储占比环形图、两级大目录自动归类（HF/PyTorch/Conda/Pip 缓存、Checkpoints、数据集）与“仅看我的 → 去文件页清理”安全路径。
- **课题组公告板与维护窗口（`/admin` → 公告与维护）**：管理员发布普通公告、重要提醒或节点级维护窗口，实时同步至 Web 顶部横幅（关闭后持久化记忆）、日历格子及所有接入的 Coding Agent。
- **跨服务器一键开号 & 安全治理（`/admin` → 跨机新增用户）**：
  - 平台**不持久化任何 root 密码**；建号复用管理员本人在「我的凭据」保存的 SSH 账号，并在内存中临时 `sudo -S useradd`，全程写入审计日志。
  - 可同步创建同名平台账号、开启**首次登录强制改密**并自动绑定各机 SSH 凭据。
  - 全局 `Ctrl+K` 命令面板支持快速跳转页面、节点终端/文件与常用操作。

---

## 目录结构

```
agent/observer-collect        # 服务器端只读采集脚本（Python3 标准库，Schema v2，装到 /usr/local/bin/observer-collect）
agent-tools/                  # 零依赖 Coding Agent 接入工具包（下载时自动注入当前平台 URL）
  SKILL.md                    #   新手零配置 Agent 技能规范与 5 条强制用卡铁律
  gpudeck_mcp.py              #   stdio MCP Server（Claude Code / Codex / Antigravity 直接挂载）
  gpudeck_cli.py              #   命令行客户端（支持账密对话登录、PAT、日历、tmux 启动与状态巡检）
backend/                      # FastAPI：认证、采集、日历、公告、Agent、tmux、日志流、硬件体检、SFTP、审计
  app/                        #   应用代码
  tests/                      #   29 个自动化测试（含内置 SSH 服务与全套 v3.x 接口/文件沙箱测试）
frontend/                     # Vue3 + Element Plus + ECharts + xterm.js（默认明亮小清新主题），产物在 frontend/dist
deploy/
  deploy.py                   # 从开发机一键部署到目标管理机（支持 --host / --port / --user / --https-port）
  remote_install.sh           # 目标服务器上的幂等安装脚本（部署完毕自动清理 /tmp 临时目录）
  gpu-panel.nginx.conf        # nginx 非标准端口 HTTPS 反代 + WebSocket + 防扫描配置
  install-observer-collect.sh # 计算节点上以 root 安装只读采集脚本
.secrets/collector_ed25519    # 平台只读采集私钥（本地生成并 gitignore，切勿提交到仓库）
```

## 快速部署指南

### 1. 生成平台只读采集密钥并构建前端

```bash
# 生成供平台只读采集用的 SSH 密钥对（已写入 .gitignore，不会被提交）
mkdir -p .secrets
ssh-keygen -t ed25519 -N "" -f .secrets/collector_ed25519

# 构建前端静态资源
cd frontend && npm install && npm run build && cd ..
```

### 2. 一键部署到主控服务器

```bash
# 可自定义 --https-port（默认 8443，建议使用非标准端口避开 80/443 扫描）
python3 deploy/deploy.py \
  --host <PANEL_SERVER_IP> \
  --port <SSH_PORT> \
  --user <SUDO_SSH_USER> \
  --https-port 8443 \
  --password '<SSH_PASSWORD>'
```

> 也可将上述部署参数保存在本地已忽略的 `.secrets/deploy.env`（`GPUDECK_DEPLOY_HOST` / `GPUDECK_DEPLOY_PORT` / `GPUDECK_DEPLOY_USER` / `GPUDECK_HTTPS_PORT`），避免每次重复输入。

部署完成后的默认目录布局：

| 项 | 位置 |
|---|---|
| 服务 | systemd `gpupanel.service`，用户 `gpupanel`，监听 `127.0.0.1:8080` |
| 代码 / 前端 / Agent 工具 | `/opt/gpu-panel/backend`、`/opt/gpu-panel/frontend/dist`、`/opt/gpu-panel/agent-tools` |
| 数据 | `/opt/gpu-panel/data/gpupanel.db`（SQLite，WAL） |
| 配置 | `/opt/gpu-panel/gpupanel.env` |
| 采集私钥 | `/opt/gpu-panel/data/collector_ed25519` |
| nginx | `/etc/nginx/conf.d/gpu-panel.conf` + `/etc/nginx/ssl/gpu-panel.crt`（自签证书） |
| 采集脚本副本 | `/opt/gpu-panel/agent/observer-collect`（供各计算节点同步） |

### 3. 在各 GPU 计算节点安装只读采集脚本

每台被监控的 GPU 节点仅需一个普通账号 `observer`，并仅授予 `sudo -n /usr/local/bin/observer-collect` 只读权限：

```bash
# 在每台计算节点以 root 执行
useradd -m -s /bin/bash observer || true
mkdir -p /home/observer/.ssh
cat > /home/observer/.ssh/authorized_keys <<'EOF'
<填入 .secrets/collector_ed25519.pub 公钥内容>
EOF
chown -R observer:observer /home/observer/.ssh
chmod 700 /home/observer/.ssh && chmod 600 /home/observer/.ssh/authorized_keys

cat > /etc/sudoers.d/observer <<'EOF'
Defaults:observer !requiretty
observer ALL=(root) NOPASSWD: /usr/local/bin/observer-collect
EOF
chmod 440 /etc/sudoers.d/observer && visudo -cf /etc/sudoers.d/observer

# 安装采集脚本（可从主控机拉取，或直接复制仓库中的 agent/observer-collect）
sudo bash deploy/install-observer-collect.sh --from-server <user@panel-host> --port <ssh_port>
```

随后打开 `https://<PANEL_SERVER_IP>:<HTTPS_PORT>`，使用管理员账号登录，在「系统管理 → 主机节点」添加需要监控的服务器（或启动前通过 `GPUPANEL_SEED_HOSTS` 环境变量初始化），约 60 秒内即可自动采集上线。

## 采集模型（低干扰）

| 循环 | 间隔（环境变量） | 说明 |
|---|---|---|
| 探活 | 60s（`GPUPANEL_PROBE_INTERVAL`） | 纯 TCP 连 SSH 端口，状态翻转写审计 `host_up` / `host_down` |
| 快指标 & 硬件体检 | 60s（`GPUPANEL_COLLECT_INTERVAL`） | GPU/PCIe/ECC/限频、CPU 温度、内存/EDAC、磁盘/只读挂载、dmesg Xid/MCE/OOM、进程/登录会话，并按小时累计 `gpu_usage_hourly` |
| 存储 & SMART 扫描 | 6h（`GPUPANEL_STORAGE_INTERVAL`） | `du -sx` 用户目录与两级缓存子目录 + `smartctl` 硬盘体检（ionice idle + nice 19） |
| 降采样 | 1h | 5 分钟粒度 rollup，原始数据保留 7 天，rollup 180 天 |

- 快采集与存储扫描**分锁**，慢扫描不会挡住快指标。
- 主机指纹首次连接固定（TOFU），指纹变化自动拒连，需管理员在「系统管理 → 重置指纹」显式放行。
- 服务器时钟与平台差超过 2 分钟时，入库时间改用平台接收时间，快照里记 `clock_skew` 并提示。

## 日常运维

```bash
# 在主控服务器上
sudo systemctl status gpupanel            # 服务状态
sudo systemctl restart gpupanel           # 重启
sudo journalctl -u gpupanel -f            # 查看日志（含每台节点采集耗时）
```

## Coding Agent 快速接入（新手推荐）

1. 登录网页端 → 点击左侧 **「Agent 接入」** → 点击 **「一键下载 SKILL.md」**（下载时后端会自动注入当前访问的平台地址）。
2. 把 `SKILL.md` 直接发给你的 **Claude Code / Codex / Cursor / Antigravity**。
3. 直接对它说你想跑什么实验——Agent 会自动下载零依赖客户端并向你询问一次 GPU Deck 用户名与密码完成登录，随后严格按照 5 条铁律完成「读公告 → 查日历避让 → 预约贴标签 → tmux 启动 → 跑完释放」。

> 进阶用户也可在同一页面生成个人 PAT 令牌，直接挂载零依赖 MCP Server（`gpudeck_mcp.py`）或使用 CLI（`gpudeck_cli.py`）。

## 安全要点

- 凭据使用主密钥（`/opt/gpu-panel/data/master.key`，0600）Fernet 加密入库；平台不持久化任何 root 密码。
- 后端仅监听 `127.0.0.1:8080`，对外仅通过 nginx 自定义非标准端口 HTTPS 提供服务，不暴露 80/443。
- 防扫描加固：关闭 `server_tokens`、纯 HTTP 请求静默断开（`497 → 444`）、输出 `robots.txt` 与 `X-Robots-Tag: noindex, nofollow`、默认关闭 `/api/docs` 与 `/api/openapi.json`（仅 `GPUPANEL_ENABLE_DOCS=1` 开启）。
- 登录失败限速（5 次/5 分钟）；JWT 12h；PAT 采用 SHA-256 哈希落库（仅创建时展示明文一次），可随时吊销；支持首次登录强制改密；所有高危操作写入审计日志。

## 本地开发 / 测试

```bash
# 后端
cd backend
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m pytest tests -q            # 28 个测试，约 6 秒
.venv/bin/python -m uvicorn app.main:app --port 8080

# 前端
cd frontend
npm install && npm run build                   # 产物 frontend/dist，由后端直接托管
npm run dev                                    # 开发模式，/api 代理到 127.0.0.1:8080
```
