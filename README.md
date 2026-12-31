# GPU Deck · 多显卡服务器监控与调度平台 (v3.1)

面向科研实验室与算法团队的轻量级多 GPU 服务器管理平台：默认**明亮小清新图表大屏**（支持深色模式切换），集只读监控、格子状双视图显卡日历、零配置 Coding Agent 接入中心（`SKILL.md` 对话式接管 + MCP + CLI + REST）、训练日志实时追踪与 Loss 曲线解析、`tmux` 工作台、多盘/Root 权限文件管理、全维硬件体检、磁盘空间治理、课题组公告/维护窗口及跨机安全开号于一体。

- **零重型运维依赖**：后端为 **FastAPI + SQLite (WAL)**，无需额外安装数据库或 Prometheus/Grafana；每台被监控的 GPU 节点只需一个零第三方依赖的只读 Python 采集脚本（`agent/observer-collect`）。
- **防扫描安全加固**：默认通过 nginx 暴露**自定义非标准 HTTPS 端口**（如 `8443` 或任意 `1024–65535` 端口），不占用 80/443；关闭 `server_tokens`、纯 HTTP 静默断开（`497 → 444`）、输出 `/robots.txt`、默认关闭 `/api/docs`。
- **支持交给 AI Agent 全自动部署**：本 README 内置完整的 **Agent 自动化部署操作手册**，可将本仓库直接交给 **Claude Code / Codex / Cursor / Antigravity** 并告诉它*“按 README.md 把 GPU Deck 部署到我们的服务器”*，由 Agent 引导并一步步完成主控端部署、计算节点配置与端到端验收。

---

## 核心功能一览

- **明亮图表总览、任务算力榜与自由监控对比（`/`、`/processes`、`/compare`）**：
  - 空卡环形分布、节点算力/显存对比柱图、集群趋势折线、温功散点图、GPU 矩阵视图、跨主机多卡同屏对比曲线、闲卡浏览器桌面提醒雷达。
  - 顶栏实时告警铃铛支持**点开即自动标为已读消红点**及单条/全部暂时忽略（异常恢复后再次发生时自动重新提醒）。
- **格子状双视图显卡使用日历（`/calendar`）**：
  - **预约与占用日历（全员 & Coding Agent 可见/可用）**：提供 **月历格子（7 列 周一~周日 + 右侧当日 24h 占用进度条详情面板）**、**周时段格子（7 天 × 4 小时时段网格）** 与 **预约清单** 三种视图，直观展示每日每时段占卡情况与维护窗口，支持快捷点击格子预约、拼卡、延长时间与提前释放。
  - **历史用卡日历 & 算力周月报（仅管理员可见）**：支持 `今天 / 近 3 天 / 近 7 天 / 近 14 天 / 近 30 天 / 近 90 天` 按自然日对齐切换，提供 **历史用卡月历热力格子**、成员 GPU·小时排行、每日算力趋势、7×24 忙闲热力图、全联动逐小时用卡明细与 CSV 导出。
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
- **全维硬件体检中心（`/health`）**：`observer-collect`（Schema v2）覆盖 GPU 掉卡检测（`expected_gpu_count`）、PCIe 速率/通道降级、限频、ECC 不可纠错、驱动版本、内核 `dmesg`（NVIDIA Xid / MCE / OOM / 磁盘 I/O 错误）、CPU 温度、内存 EDAC、只读挂载与硬盘 `smartctl` SMART 磨损/坏道体检，自动生成集群健康评分。
- **磁盘空间治理助手（`/storage`）**：各节点挂载点水位条、成员跨机存储占比环形图、两级大目录自动归类（HF/PyTorch/Conda/Pip 缓存、Checkpoints、数据集）与“仅看我的 → 去文件页清理”精准直达路径。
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

---

## 给 AI Agent 与工程师的自动化部署操作手册（Deployment Runbook）

> **致用户**：如果你正在使用 **Claude Code / Codex / Cursor / Antigravity** 等 AI Coding Agent，可以直接克隆本仓库并对它说：
> **“请阅读 `README.md` 中的部署操作手册，按步骤询问我的服务器信息，帮我把 GPU Deck 部署到我们的实验室集群并完成验收。”**
>
> **致 AI Agent**：请严格按照以下 **Phase 0 → Phase 5** 顺序执行；**切勿臆造任何 IP、端口、用户名或密码，切勿将任何密码、私钥或真实集群 IP 写入被 git 跟踪的文件。**

### 架构与前置条件

GPU Deck 由两部分组成（主控服务器本身通常也是被监控的 GPU 节点之一）：
1. **主控服务器（1 台 Linux，Ubuntu/Debian 推荐）**：运行 FastAPI（`127.0.0.1:8080`，systemd `gpupanel.service`）+ SQLite + nginx 自定义端口 HTTPS 反代。
   - 所需系统包：`python3`（3.10+）、`python3-venv`、`nginx`、`openssl`、`curl`。
2. **GPU 计算节点（1~N 台 Linux，可包含主控服务器自身）**：只需 Python 3 标准库 + `nvidia-smi`；创建低权限只读账号 `observer` 并仅授予 `sudo -n /usr/local/bin/observer-collect`。
   - 可选系统包：`smartmontools`（装上即可解锁硬盘 SMART 磨损/坏道体检）。
3. **执行部署的开发机 / Agent 所在机器**：需安装 `Node.js 18+`（用于构建前端）和 `Python 3.10+`（需 `asyncssh` 库，运行 `deploy/deploy.py`）。

---

### Phase 0：向用户收集部署参数（Agent 必做，缺一不可）

开始执行命令前，Agent 必须先向用户确认以下信息：

| 类别 | 需要询问的内容 | 说明 / 默认值 |
|---|---|---|
| 主控服务器 | `PANEL_HOST`（IP 或域名）、`PANEL_SSH_PORT`、`PANEL_SUDO_USER`、`PANEL_SUDO_PASS` | 用于运行 Web 平台；SSH 账号需具备 `sudo` 权限 |
| 对外访问端口 | `HTTPS_PORT` | 建议 `1024–65535` 非标准端口（默认 `8443`），避开 80/443 扫描 |
| 被监控 GPU 节点列表 | 每台节点的：`显示名`、`IP`、`SSH 端口`、`sudo 账号与密码`、`预期 GPU 张数（可选）` | 若主控服务器本身也有 GPU，应一并列入监控节点 |
| 初始管理员名（可选） | `GPUPANEL_ADMIN_USER` | 默认 `admin`；首次启动无用户时自动生成随机密码打印到日志 |

---

### Phase 1：本地准备采集密钥与构建前端

在仓库根目录执行（Linux / macOS / Windows 均可）：

```bash
# 1. 生成供平台只读采集专用的 SSH 密钥对（.secrets/ 已写入 .gitignore，切勿提交到 Git）
mkdir -p .secrets
if [ ! -f .secrets/collector_ed25519 ]; then
  ssh-keygen -t ed25519 -N "" -f .secrets/collector_ed25519
fi

# 2. 准备本地 Python 环境（仅需 asyncssh 即可跑 deploy.py；也可直接装 backend/requirements.txt）
python3 -m venv backend/.venv
backend/.venv/bin/pip install -q -r backend/requirements.txt   # Windows 为 backend\.venv\Scripts\pip.exe

# 3. 构建前端静态产物（输出到 frontend/dist/index.html，部署时由 deploy.py 自动打包）
cd frontend && npm install && npm run build && cd ..
```

> **Windows 环境注意**：确保 `agent/observer-collect`、`deploy/remote_install.sh`、`deploy/gpu-panel.nginx.conf` 为 **LF 换行**（仓库 `.gitattributes` 已强制配置；如脚本被编辑器改成 CRLF，在 Linux 上执行会报 `\r: No such file or directory`）。

---

### Phase 2：检查主控服务器依赖并部署主控平台

#### 2.1 检查并安装主控机基础依赖（不修改已有 nginx 站点）

在主控服务器上检查 `python3-venv`、`nginx`、`openssl`、`curl`：

```bash
# 在主控服务器执行（如均已安装可跳过）
sudo apt-get update && sudo apt-get install -y python3-venv nginx openssl curl
```

> **安全边界**：`remote_install.sh` 只写入 `/etc/nginx/conf.d/gpu-panel.conf`（监听自定义 `HTTPS_PORT`），**绝不修改 `/etc/nginx/sites-enabled/*` 下已有的其他业务或镜像站点**。

#### 2.2 一键部署主控平台

在开发机仓库根目录执行：

```bash
# Linux / macOS 用 backend/.venv/bin/python；Windows 用 backend\.venv\Scripts\python.exe
backend/.venv/bin/python deploy/deploy.py \
  --host <PANEL_HOST> \
  --port <PANEL_SSH_PORT> \
  --user <PANEL_SUDO_USER> \
  --https-port <HTTPS_PORT> \
  --password '<PANEL_SUDO_PASS>'
```

> **提示**：可将常用非敏感参数写入本地已忽略的 `.secrets/deploy.env`（`GPUDECK_DEPLOY_HOST`、`GPUDECK_DEPLOY_PORT`、`GPUDECK_DEPLOY_USER`、`GPUDECK_HTTPS_PORT`），后续升级迭代时无需重复传参。`deploy.py` 支持**幂等重复执行**（更新代码并重启服务，不会覆盖已有 `/opt/gpu-panel/gpupanel.env` 和数据库）。

#### 2.3 获取首次启动生成的初始管理员密码

首次部署且数据库为空时，平台会自动创建初始管理员并把随机密码打印到 systemd 日志：

```bash
# 在主控服务器上查看初始管理员账号与密码
sudo journalctl -u gpupanel -n 80 --no-pager | grep -A 2 "已创建首个管理员"
```

> **如需自定义初始管理员名或密码**：可在首次启动前编辑 `/opt/gpu-panel/gpupanel.env`（设置 `GPUPANEL_ADMIN_USER` / `GPUPANEL_ADMIN_PASSWORD`）后重启服务；注意 `gpupanel.env` 供 systemd `EnvironmentFile` 读取且包含带空格的值，**不要在 bash 中直接 `source /opt/gpu-panel/gpupanel.env`**。

部署完成后主控服务器上的目录布局：

| 项 | 路径 |
|---|---|
| 系统服务 | systemd `gpupanel.service`（运行用户 `gpupanel`，仅监听 `127.0.0.1:8080`） |
| 代码 / 前端 / Agent 工具 | `/opt/gpu-panel/backend`、`/opt/gpu-panel/frontend/dist`、`/opt/gpu-panel/agent-tools` |
| SQLite 数据库 & 主密钥 | `/opt/gpu-panel/data/gpupanel.db`、`/opt/gpu-panel/data/master.key`（`0600`） |
| 配置文件 | `/opt/gpu-panel/gpupanel.env`（`0600`） |
| 采集私钥 | `/opt/gpu-panel/data/collector_ed25519`（`0600`） |
| nginx 配置与自签证书 | `/etc/nginx/conf.d/gpu-panel.conf`、`/etc/nginx/ssl/gpu-panel.{crt,key}` |
| 采集脚本副本 | `/opt/gpu-panel/agent/observer-collect` |

---

### Phase 3：初始化所有被监控的 GPU 计算节点（含主控服务器自身！）

**对每一台需要监控的 GPU 节点**（包括主控服务器自己，如果它也有 GPU），以 `root` / `sudo` 执行以下幂等配置：

1. 将本地 `.secrets/collector_ed25519.pub` 的公钥内容记为 `<COLLECTOR_PUBKEY>`，将仓库中的 `agent/observer-collect`（LF 换行）上传到目标机 `/tmp/observer-collect`。
2. 在目标节点执行：

```bash
set -euo pipefail

# 1. 安装只读采集脚本（root:root 0755）
install -o root -g root -m 0755 /tmp/observer-collect /usr/local/bin/observer-collect
rm -f /tmp/observer-collect

# 2. 创建 observer 账号并确保密码位未被 '!' / 'L' 锁定（否则部分 OpenSSH 会拒绝公钥登录）
id -u observer >/dev/null 2>&1 || useradd -m -s /bin/bash observer
if passwd -S observer 2>/dev/null | grep -q " L "; then
  usermod -p "*" observer || true
fi

# 3. 写入平台只读采集公钥
mkdir -p /home/observer/.ssh
PUBKEY='<替换为 .secrets/collector_ed25519.pub 整行内容>'
grep -Fq "$PUBKEY" /home/observer/.ssh/authorized_keys 2>/dev/null || printf '%s\n' "$PUBKEY" >> /home/observer/.ssh/authorized_keys
chown -R observer:observer /home/observer/.ssh
chmod 700 /home/observer/.ssh && chmod 600 /home/observer/.ssh/authorized_keys

# 4. 配置最小权限 sudoers（仅允许免密执行这一条只读脚本）
cat > /etc/sudoers.d/observer <<'EOF'
Defaults:observer !requiretty
observer ALL=(root) NOPASSWD: /usr/local/bin/observer-collect
EOF
chmod 440 /etc/sudoers.d/observer
visudo -cf /etc/sudoers.d/observer

# 5. 可选：安装 smartmontools 开启硬盘 SMART 磨损/坏道体检
# sudo apt-get install -y smartmontools

# 6. 单节点本地自检（应输出含 "schema": 2 与 "gpus" 的 JSON）
sudo -u observer sudo -n /usr/local/bin/observer-collect | head -c 400
```

> **踩坑提示**：
> - 本地自检请使用 `sudo -u observer sudo -n /usr/local/bin/observer-collect`，**避免使用 `su - observer -s /bin/sh`**（部分服务器 `/etc/profile.d/*.sh` 含 bash 语法会导致 `/bin/sh` 报错）。
> - 若某台节点的用户数据目录挂载在非 `/home`、非 `/mnt/*` 路径（例如 `/data`），可在该节点创建 `/etc/observer-collect.json` 指定扫描根目录：`{"storage_roots": ["/home", "/data"]}`。
> - 也可直接使用仓库脚本 `sudo bash deploy/install-observer-collect.sh --from-server <user@panel-host> --port <ssh_port>` 仅同步采集脚本本身。

---

### Phase 4：在平台中注册计算节点并触发首次采集

Agent 可直接通过 HTTPS API 完成批量录入（无需人工逐台点网页）：

```bash
# 1. 使用 Phase 2.3 获取的管理员账号登录换取 JWT
TOKEN=$(curl -sk -X POST "https://<PANEL_HOST>:<HTTPS_PORT>/api/auth/login" \
  -H "Content-Type: application/json" \
  -d '{"username":"<ADMIN_USER>","password":"<ADMIN_PASS>"}' | python3 -c "import sys,json; print(json.load(sys.stdin)['token'])")

# 2. 为每台 GPU 节点注册主机（expected_gpu_count 设为实际装卡数以开启掉卡告警）
curl -sk -X POST "https://<PANEL_HOST>:<HTTPS_PORT>/api/admin/hosts" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name":"gpu-01","ip":"<NODE_IP>","ssh_port":22,"expected_gpu_count":4,"note":"4x RTX 4090"}'

# 3. 立即触发一次全量快采集（无需等待 60s 周期）
curl -sk -X POST "https://<PANEL_HOST>:<HTTPS_PORT>/api/admin/collect-all?mode=fast" \
  -H "Authorization: Bearer $TOKEN"
```

> 也可在首次启动前于 `gpupanel.env` 中通过 `GPUPANEL_SEED_HOSTS` 传入 JSON 数组自动初始化节点列表，例如：
> `GPUPANEL_SEED_HOSTS=[{"name":"gpu-01","ip":"192.0.2.10","ssh_port":22,"note":"4x RTX 4090"}]`

---

### Phase 5：端到端验收清单（Agent 汇报“部署完成”前必须逐项验证）

| # | 验收项 | 验证方法 | 预期结果 |
|---|---|---|---|
| 1 | 后端与 nginx 存活 | `curl -sk https://<PANEL_HOST>:<HTTPS_PORT>/api/health` | HTTP `200`，返回 `{"ok":true,...}` |
| 2 | 防扫描加固生效 | `curl -sk -o /dev/null -w "%{http_code}\n" https://<PANEL_HOST>:<HTTPS_PORT>/api/docs` | HTTP `404`（Swagger 默认关闭） |
| 3 | Agent 技能包动态地址注入 | `curl -sk https://<PANEL_HOST>:<HTTPS_PORT>/api/agent/download/SKILL.md \| head -n 8` | HTTP `200`，已自动替换为真实平台 URL，无 `{{GPUDECK_URL}}` |
| 4 | 临时目录清理 | 在主控机检查 `ls /tmp/gpu-panel-src*` | 不存在（避免私钥副本残留） |
| 5 | 全节点 Schema v2 采集 | 调用 `GET /api/hosts`（携带管理员 Token） | 所有在线节点 `status=="online"`、`snapshot.schema==2`、`gpus` 数量正确 |
| 6 | 交付用户收尾动作 | 提醒用户 | 1) 登录 `https://<PANEL_HOST>:<HTTPS_PORT>` 立即修改初始管理员密码；2) 在「我的凭据」保存各机个人 SSH 账号以启用终端/文件/tmux |

---

### 常见部署排障速查（Agent 自救指南）

| 报错现象 | 根因 | 修复方式 |
|---|---|---|
| `sudo: a password is required` | 目标节点缺少 `/etc/sudoers.d/observer` 或权限不对 | 重新按 Phase 3 第 4 步写入并确保 `chmod 440`、`visudo -cf` 通过 |
| `Permission denied (publickey)` | `observer` 密码位被锁定或 `.ssh` 权限不对 | 执行 `usermod -p "*" observer`，确保 `.ssh` 为 `700`、`authorized_keys` 为 `600`、属主 `observer:observer` |
| `主机指纹发生变化` | 目标机重装系统/重建了 SSH host key（TOFU 保护） | 管理员在「系统管理 → 主机节点 → 重置指纹」显式放行 |
| `/usr/bin/env: 'python3\r': No such file` | Windows 下上传了 CRLF 换行的 `observer-collect` | 将文件转为 LF 换行后重新 `install -m 0755` |
| 硬盘 SMART 体检显示 0 块盘 | 节点未安装 `smartmontools`（或尚未跑到 6h 存储扫描） | 节点安装 `smartmontools` 后，在「系统管理 → 系统健康」点「全量存储扫描」 |
| 防火墙阻断访问 | 主控机启用了 `ufw` / `firewalld` / 云安全组 | 放行自定义 `HTTPS_PORT/tcp`（`remote_install.sh` 会自动放行 `ufw`） |

---

## 环境变量参考（`/opt/gpu-panel/gpupanel.env`）

| 变量名 | 默认值 | 说明 |
|---|---|---|
| `GPUPANEL_DATA_DIR` | `/opt/gpu-panel/data` | SQLite 数据库、加密主密钥与采集私钥目录 |
| `GPUPANEL_STATIC_DIR` | `/opt/gpu-panel/frontend/dist` | 前端静态构建目录 |
| `GPUPANEL_COLLECTOR_KEY` | `<data_dir>/collector_ed25519` | 只读采集 SSH 私钥路径 |
| `GPUPANEL_COLLECTOR_USER` | `observer` | 计算节点只读采集账号名 |
| `GPUPANEL_COLLECT_CMD` | `sudo -n /usr/local/bin/observer-collect` | 采集执行命令 |
| `GPUPANEL_PROBE_INTERVAL` | `60` | TCP 探活周期（秒，最低 10） |
| `GPUPANEL_COLLECT_INTERVAL` | `60` | 快指标与硬件体检采集周期（秒，最低 15） |
| `GPUPANEL_STORAGE_INTERVAL` | `21600` | 存储目录与 SMART 扫描周期（秒，默认 6 小时） |
| `GPUPANEL_RAW_RETENTION_DAYS` | `7` | 原始分钟级指标保留天数 |
| `GPUPANEL_ROLLUP_RETENTION_DAYS` | `180` | 5 分钟降采样历史保留天数 |
| `GPUPANEL_ADMIN_USER` | `admin` | 首次建库无用户时的初始管理员名 |
| `GPUPANEL_ADMIN_PASSWORD` | 随机生成 | 可选：指定首次初始管理员密码 |
| `GPUPANEL_SEED_HOSTS` | 空 | 可选：首次建库时自动导入的主机 JSON 数组 |
| `GPUPANEL_TRUST_PROXY` | `1` | 信任本机 nginx 转发的 `X-Forwarded-*` 头 |
| `GPUPANEL_ENABLE_DOCS` | `0` | 默认关闭 `/api/docs` 与 `/api/openapi.json`（设 `1` 开启） |

> 修改 `/opt/gpu-panel/gpupanel.env` 后执行 `sudo systemctl restart gpupanel` 生效。

---

## 日常运维

```bash
# 在主控服务器上
sudo systemctl status gpupanel            # 服务状态
sudo systemctl restart gpupanel           # 重启服务
sudo journalctl -u gpupanel -f            # 实时日志（含每台节点采集耗时与错误）
```

## Coding Agent 快速接入（部署完成后的日常使用）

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
.venv/bin/python -m pytest tests -q            # 29 个测试（含内置真实 SSH 服务），约 7 秒
.venv/bin/python -m uvicorn app.main:app --port 8080

# 前端
cd frontend
npm install && npm run build                   # 产物 frontend/dist，由后端直接托管
npm run dev                                    # 开发模式，/api 代理到 127.0.0.1:8080
```
