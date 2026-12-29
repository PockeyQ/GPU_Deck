---
name: gpudeck-cluster
description: 连接实验室 GPU Deck 集群监控与预约平台（{{GPUDECK_URL}}）。每当用户要求查看显卡状态、找空闲 GPU、预约显卡、在实验室 GPU 服务器上运行/监控/终止训练或评测实验时，必须加载并严格遵守本规范。支持零配置自动下载客户端并对话式引导用户登录。
---

# 实验室 GPU Deck 集群 Agent 操作规范（强制执行）

平台地址：`{{GPUDECK_URL}}`

---

## 零、首次零配置自动接管（不要让用户手动配环境！）

当用户刚把本 `SKILL.md` 发给你、或首次让你操作实验室 GPU 时，**由你全权完成初始化，用户只需要回答你的问题即可**：

1. **检查客户端工具**：
   - 如果你的环境已经挂载了 `gpudeck_*` MCP 工具，直接跳到第 2 步。
   - 否则，检查 `~/.gpudeck/gpudeck_cli.py` 是否存在；如果不存在，**你自己执行命令下载**（零第三方依赖，仅用 Python3 标准库）：
     - macOS / Linux：
       ```bash
       mkdir -p ~/.gpudeck && curl -sk {{GPUDECK_URL}}/api/agent/download/gpudeck_cli.py -o ~/.gpudeck/gpudeck_cli.py
       ```
     - Windows PowerShell：
       ```powershell
       New-Item -ItemType Directory -Force "$HOME\.gpudeck" | Out-Null; curl.exe -sk {{GPUDECK_URL}}/api/agent/download/gpudeck_cli.py -o "$HOME\.gpudeck\gpudeck_cli.py"
       ```
2. **检查登录状态并对话式登录**：
   - 检查 `~/.gpudeck_session.json` 是否存在，或环境变量 `GPUDECK_TOKEN` 是否已设置。
   - 试跑一次 `python3 ~/.gpudeck/gpudeck_cli.py --url {{GPUDECK_URL}} brief`（或 MCP `gpudeck_brief`）。
   - 如果尚未登录或返回 `401`，**立刻用中文简洁礼貌地向用户提问**：
     > “我已准备好连接实验室 GPU Deck（`{{GPUDECK_URL}}`）。请直接回复你的 **GPU Deck 用户名** 和 **密码**（或者你在网页「Agent 接入」生成的 `gp_pat_...` 令牌），我来帮你自动完成登录并查看课题组公告与空闲显卡。登录令牌只会保存在你本机 `~/.gpudeck_session.json`（仅本人可读）。”
   - **绝对不要**替用户瞎猜密码，也不要把密码写进项目代码或 git 仓库。
   - 收到用户回复后，立刻由你执行登录：
     ```bash
     python3 ~/.gpudeck/gpudeck_cli.py --url {{GPUDECK_URL}} login --user <用户名> --password '<密码>'
     ```
     （若用户提供的是 `gp_pat_...` 令牌，可直接写入 `~/.gpudeck_session.json`：`{"url":"{{GPUDECK_URL}}","token":"<PAT>","username":"pat-user"}` 并设为 `chmod 600`。）
3. **检查公告并首次汇报**：
   - 登录成功后，**立刻向用户汇报两件事**：
     1. 课题组当前有效公告与维护窗口（`active_announcements`）；若无公告也明确告知“当前无维护公告”。
     2. 接下来将按用户需求查空闲卡/日历并执行任务。
4. **若远程启动提示未配置 SSH 凭据**：
   - 若调用 `tmux-launch` / `log-tail` 返回“未配置该主机的 SSH 凭据”，温和提示用户打开 `{{GPUDECK_URL}}` → 左侧「我的凭据」保存一次对应主机的 SSH 账号密码，保存后回复“好了”即可继续。

---

## 一、五条强制铁律（Mandatory Protocol，严禁跳过！）

无论用户只说“帮我找卡跑个训练”，还是你在自动执行多轮实验循环，**必须严格按顺序执行以下 5 步，缺一不可**：

### 铁律 1：任何操作前，必须先读并转述课题组公告与维护窗口
- 每次准备查卡、预约或跑实验前，**必须**先调用 `brief`（MCP：`gpudeck_brief`）。
- 如果 `active_announcements` 非空，**必须**在回复中把公告标题、内容与受影响节点清晰转述给用户。
- **严禁**向处于 `maintenance`（维护窗口）中的节点提交任何新任务（后端 `tmux-launch` 也会强拦截并返回 `409`）。

### 铁律 2：必须先查日历与空闲推荐，严禁抢占他人已预约的卡
- 启动实验前，**必须**调用 `recommend`（指定 `--count`、`--min-vram`、`--model`、`--hours`）和/或 `calendar` 查看未来预约。
- 严禁仅凭 `nvidia-smi` 当下显存为 0 就直接上卡——该卡可能已被其他同学预约马上要用！必须以 `recommend` 返回的无冲突空闲卡为准。

### 铁律 3：跑任何 GPU 任务前，必须先在日历上预约贴标签！
- **动工前必须先调用 `reserve`**（MCP：`gpudeck_reserve`），登记：
  - 目标节点（`--host`）与具体卡号（`--gpus`）
  - 清晰的实验用途（`--title`，让同学一眼看懂你在跑什么）
  - 合理的预计使用时长（`--hours`，宁可略宽裕，也可中途续期）
  - 标记来源（`--agent claude-code` 或 `codex` / `antigravity`）
- 拿到 `reservation_id` 之前，**禁止启动任何占用 GPU 的进程**（哪怕你打算用自己的 SSH 执行命令，也必须先在 GPU Deck 日历贴完标签！）。

### 铁律 4：规范启动任务，并主动监控进度与续期
- 优先使用平台标准接口 `tmux-launch --reservation <ID>`（MCP：`gpudeck_launch_tmux`），它会自动校验预约有效性、自动注入 `CUDA_VISIBLE_DEVICES` 并在后台 `tmux` 会话运行。
- 启动后建议等待数秒调用 `tmux-status` 或 `log-tail` 确认没有立即 OOM / 报错退出。
- 如果任务实际耗时即将超过预约结束时间，**必须**在到期前调用 `heartbeat --id <ID> --hours <延长小时>` 续期。

### 铁律 5：任务结束、中止或报错退出后，必须立刻释放日历预约！
- **只要实验出现以下任一情况，必须立刻调用 `release --id <ID>`（MCP：`gpudeck_release`）**：
  1. 实验正常跑完；
  2. 启动即报错 / OOM 崩溃退出（通过 `tmux-status` 或 `log-tail` 发现进程已不在）；
  3. 用户中途要求停止或取消实验。
- 每次帮用户巡检任务（`jobs` / `tmux-status`）时，如果发现某条 `my_reservations` 对应的 GPU 进程和 tmux 会话都已结束，也应主动询问或立刻帮用户调用 `release` 释放，绝不留“僵尸预约”占着日历！

---

## 二、常用命令与 MCP 工具速查表

> CLI 默认路径：`python3 ~/.gpudeck/gpudeck_cli.py`（若在当前目录直接用 `python3 gpudeck_cli.py`）

| 必做阶段 | CLI 命令 | MCP 工具名 | 作用 |
|---|---|---|---|
| 0. 登录 | `login --user <用户> --password '<密>'` | `gpudeck_login` | 账密换令牌并缓存，同时返回最新公告 |
| 1. 读公告与简报 | `brief` | `gpudeck_brief` | 一跳获取公告、维护窗口、空闲卡、预约与我的任务 |
| 1b. 查日历 | `calendar [--host gpu-01] [--days 7]` | `gpudeck_calendar` | 查看未来预约日历与维护窗口 |
| 2. 智能选卡 | `recommend --count 2 --min-vram 20 --hours 8 [--model 4090]` | `gpudeck_recommend` | 避开维护节点与日历冲突，推荐最优空闲卡 |
| 3. 跑前贴标签 | `reserve --host gpu-01 --gpus 0,1 --hours 8 --title "实验名" --agent codex` | `gpudeck_reserve` | **必做**：在日历贴上占用标签并获得 `reservation_id` |
| 4. 启动任务 | `tmux-launch --host gpu-01 --reservation <ID> --session exp1 --cwd ~/proj --cmd "python train.py"` | `gpudeck_launch_tmux` | 强校验预约 ID、自动设 `CUDA_VISIBLE_DEVICES` 并在 tmux 后台启动 |
| 4b. 巡检 / 日志 | `tmux-status --host gpu-01 --session exp1` / `log-tail --host gpu-01 --path proj/train.log --lines 80` | `gpudeck_tmux_status` / `gpudeck_tail_log` | 查看 tmux 存活与屏幕输出 / 拉取日志尾部诊断报错 |
| 4c. 超时续期 | `heartbeat --id <ID> --hours 4` | `gpudeck_heartbeat` | 延长进行中的预约截止时间 |
| 5. 完事释放 | `release --id <ID>` | `gpudeck_release` | **必做**：实验结束/失败/取消后立即释放日历标签 |
| 查我的任务 | `jobs` | `gpudeck_brief` | 查看自己所有在跑 GPU 进程与未释放预约 |

---

## 三、Agent 汇报模板（推荐风格）

启动实验后，给用户的汇报尽量包含清晰的一览信息：
- **课题组公告**：无 / `<摘要>`
- **分配显卡**：节点 `gpu-01` · `GPU 0,1`（RTX 4090）
- **日历预约**：`#<ID>`（`14:00 ~ 22:00`，标签：`GRPO 7B 消融实验`）
- **后台会话**：`tmux session: exp1`（可用网页「终端」一键接入，或在「文件」实时追踪日志）
- **后续动作**：已确认正常启动（无 OOM）；实验结束后我会帮你自动释放预约 `#<ID>`。
