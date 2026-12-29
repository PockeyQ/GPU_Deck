<template>
  <div class="agent-page">
    <!-- ==================== 新手 30 秒零配置上手卡片（主打！） ==================== -->
    <section class="panel starter-hero">
      <div class="sh-top">
        <div class="hero-title">
          <span class="h-ico"><Icon name="bot" :size="22" /></span>
          <div>
            <div class="title-line">
              <h2>Coding Agent 接入中心</h2>
              <span class="pill pill-idle">新手推荐 · 零配置</span>
            </div>
            <p class="muted small">
              不用折腾 JSON 配置文件！只要把 <code>SKILL.md</code> 发给 Claude Code / Codex / Cursor / Antigravity，剩下的下载脚本、问你登录、查公告、预约日历、tmux 跑实验、跑完释放全由 Agent 自动完成。
            </p>
          </div>
        </div>

        <div class="hero-actions">
          <a class="primary-dl" href="/api/agent/download/SKILL.md" download>
            ⬇ 一键下载 SKILL.md
          </a>
          <el-button plain @click="copy(starterPrompt)">
            复制给 Agent 的开场白
          </el-button>
        </div>
      </div>

      <!-- 3-Step Visual Guide -->
      <div class="guide-steps">
        <div class="gs-card">
          <span class="gs-badge">第 1 步</span>
          <h4>下载 SKILL.md</h4>
          <p>点击上方按钮下载 <code>SKILL.md</code>（已自动内置本平台地址 <code>{{ origin }}</code> 和实验室用卡铁律）。</p>
        </div>
        <div class="gs-card">
          <span class="gs-badge">第 2 步</span>
          <h4>直接发给你的 Agent</h4>
          <p>把 <code>SKILL.md</code> 拖进 Claude Code / Codex / Cursor / Antigravity 对话框，或放进技能目录，直接说你要跑什么实验。</p>
        </div>
        <div class="gs-card">
          <span class="gs-badge">第 3 步</span>
          <h4>答复一次账号密码即可</h4>
          <p>Agent 会自己下载脚本并<strong>主动问你一次 GPU Deck 账号密码</strong>完成登录，后续查公告、约卡、启动和释放全自动完成！</p>
        </div>
      </div>

      <!-- Click-to-copy Example Dialog Prompts -->
      <div class="prompt-bank">
        <div class="pb-label">试试直接这样对 Agent 说（点击即可复制）：</div>
        <div class="pb-chips">
          <button
            v-for="(ex, i) in examplePrompts"
            :key="i"
            type="button"
            class="prompt-chip"
            @click="copy(ex)"
          >
            <span>💬 {{ ex }}</span>
            <span class="pc-copy">复制</span>
          </button>
        </div>
      </div>

      <!-- SSH Credential Reminder -->
      <div class="cred-tip">
        <span>
          💡 <strong>小贴士：</strong>如果你想让 Agent 帮你远程 <code>tmux</code> 启动训练或拉取日志，只需提前到「我的凭据」保存一次各台服务器的 SSH 账号密码。
        </span>
        <el-button link type="primary" size="small" @click="$router.push('/credentials')">
          去配置我的凭据 →
        </el-button>
      </div>
    </section>

    <!-- ==================== 5 条强制铁律（已写入 SKILL.md 与后端校验） ==================== -->
    <section class="panel rules-panel">
      <div class="panel-head">
        <span class="panel-title">
          <Icon name="shield" :size="16" />
          <span>Agent 自动跑实验的 5 条强制铁律</span>
          <span class="pill pill-primary">已内置于 SKILL.md + MCP + 后端强校验</span>
        </span>
      </div>
      <div class="rules-grid">
        <div class="rule-item">
          <span class="r-num">1</span>
          <div>
            <b>必看并转述公告</b>
            <small>每次接入先读课题组公告，严禁向维护窗口节点提交任务（后端 409 强拦截）</small>
          </div>
        </div>
        <div class="rule-item">
          <span class="r-num">2</span>
          <div>
            <b>必查日历避冲突</b>
            <small>先看空闲卡与未来预约日历，绝不盲目抢占其他同学预约的显卡</small>
          </div>
        </div>
        <div class="rule-item">
          <span class="r-num">3</span>
          <div>
            <b>跑前必预约贴标签</b>
            <small>动工前先在日历登记卡号、用途与预计时长，拿到预约 ID 才允许启动</small>
          </div>
        </div>
        <div class="rule-item">
          <span class="r-num">4</span>
          <div>
            <b>带预约 ID 启 tmux</b>
            <small>自动注入 CUDA_VISIBLE_DEVICES，启动后检查日志与超时自动续期</small>
          </div>
        </div>
        <div class="rule-item">
          <span class="r-num">5</span>
          <div>
            <b>结束/报错必释放</b>
            <small>实验跑完、OOM 退出或手动停止后立刻释放日历标签，不留僵尸占用</small>
          </div>
        </div>
      </div>
    </section>

    <!-- ==================== 进阶配置 & 在线试跑（折叠/分页，不打扰新手） ==================== -->
    <section class="panel">
      <div class="panel-head">
        <span class="panel-title">
          <Icon name="terminal" :size="16" />
          <span>进阶配置与工具箱（MCP / 个人令牌 PAT / 命令行 / 在线测试）</span>
        </span>
        <div class="dl-group">
          <a class="dl-btn" href="/api/agent/download/gpudeck_mcp.py" download>下载 MCP Server</a>
          <a class="dl-btn" href="/api/agent/download/gpudeck_cli.py" download>下载 CLI 脚本</a>
          <a class="dl-btn" href="/api/agent/download/SKILL.md" download>下载 SKILL.md</a>
        </div>
      </div>

      <div class="panel-body">
        <el-tabs v-model="advTab">
          <!-- Tab 1: Live Brief Tester -->
          <el-tab-pane label="在线试跑（看 Agent 会收到什么）" name="brief">
            <div class="adv-bar">
              <span class="muted small">点击按钮模拟 Agent 首次调用 <code>GET /api/agent/brief</code>，实时查看它会收到的公告、空闲卡与预约日历。</span>
              <el-button size="small" type="primary" :loading="testingBrief" @click="runBrief">立即测试</el-button>
            </div>
            <pre class="code-box mono tall">{{ briefOutput || '点击右上角「立即测试」，查看当前 Agent 接入后会收到的实时 JSON 简报。' }}</pre>
          </el-tab-pane>

          <!-- Tab 2: Personal Agent Tokens (PAT) -->
          <el-tab-pane label="个人免密令牌（PAT）" name="pat">
            <div class="adv-bar">
              <span class="muted small">新手直接把账号密码回复给 Agent 即可；若你希望长期免密挂载 MCP Server，可在此生成一个可随时吊销的 PAT 令牌。</span>
              <el-button type="primary" size="small" @click="openNewToken">生成新令牌</el-button>
            </div>

            <el-alert
              v-if="freshToken"
              type="success"
              show-icon
              :closable="false"
              style="margin-bottom: 12px"
            >
              <template #title>
                新令牌仅展示一次，请立即复制：
                <code class="mono">{{ freshToken }}</code>
                <el-button link type="primary" size="small" style="margin-left: 8px" @click="copy(freshToken)">复制令牌</el-button>
              </template>
            </el-alert>

            <el-table :data="tokens" v-loading="loadingTokens" size="small" empty-text="还没有签发 Agent Token（也可直接使用账号密码对话登录）">
              <el-table-column prop="name" label="名称" width="170" />
              <el-table-column label="前缀" width="160">
                <template #default="{ row }"><span class="mono">{{ row.token_prefix }}</span></template>
              </el-table-column>
              <el-table-column prop="scopes" label="作用域" width="150">
                <template #default="{ row }"><span class="pill pill-muted mono">{{ row.scopes }}</span></template>
              </el-table-column>
              <el-table-column label="到期时间" width="160">
                <template #default="{ row }"><span class="num small">{{ row.expires_at ? fmtTime(row.expires_at) : '永不过期' }}</span></template>
              </el-table-column>
              <el-table-column label="最近使用" width="160">
                <template #default="{ row }"><span class="num small muted">{{ row.last_used_at ? fmtTime(row.last_used_at) : '尚未使用' }}</span></template>
              </el-table-column>
              <el-table-column label="状态" width="84">
                <template #default="{ row }">
                  <span class="pill" :class="row.revoked ? 'pill-hot' : 'pill-idle'">{{ row.revoked ? '已吊销' : '有效' }}</span>
                </template>
              </el-table-column>
              <el-table-column label="操作" width="90">
                <template #default="{ row }">
                  <el-button v-if="!row.revoked" link type="danger" size="small" @click="revoke(row)">吊销</el-button>
                </template>
              </el-table-column>
            </el-table>
          </el-tab-pane>

          <!-- Tab 3: MCP Config -->
          <el-tab-pane label="MCP Server 配置（Claude Code / Codex）" name="mcp">
            <div class="adv-bar">
              <span class="muted small">下载 <code>gpudeck_mcp.py</code> 后，把下方配置写入 MCP 配置文件即可让 Agent 原生调用工具（零第三方依赖）。</span>
              <el-button size="small" plain @click="copy(mcpSnippet)">复制 MCP 配置</el-button>
            </div>
            <pre class="code-box mono">{{ mcpSnippet }}</pre>
          </el-tab-pane>

          <!-- Tab 4: CLI & REST -->
          <el-tab-pane label="CLI 命令行 & REST 接口" name="cli">
            <div class="adv-bar">
              <span class="muted small">零依赖单文件脚本，Agent 会按 <code>SKILL.md</code> 自动下载并调用以下命令：</span>
              <el-button size="small" plain @click="copy(cliSnippet)">复制 CLI 示例</el-button>
            </div>
            <pre class="code-box mono">{{ cliSnippet }}</pre>
          </el-tab-pane>
        </el-tabs>
      </div>
    </section>

    <!-- Create Token Dialog -->
    <el-dialog v-model="tokDialog" title="签发个人 Agent 令牌" width="440px">
      <el-form label-width="90px">
        <el-form-item label="令牌名称">
          <el-input v-model="tokForm.name" placeholder="例如：claude-code-laptop / codex" />
        </el-form-item>
        <el-form-item label="有效期(天)">
          <el-input-number v-model="tokForm.expires_days" :min="1" :max="365" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="tokDialog = false">取消</el-button>
        <el-button type="primary" :loading="creatingTok" @click="createTok">立即生成</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { del, get, post } from '../api'
import { copyText, fmtTime } from '../format'
import { store } from '../store'
import Icon from '../components/Icon.vue'

const origin = computed(() => window.location.origin)
const tokens = ref([])
const loadingTokens = ref(false)
const freshToken = ref('')
const tokDialog = ref(false)
const creatingTok = ref(false)
const tokForm = reactive({ name: 'claude-code', expires_days: 90 })

const advTab = ref('brief')
const testingBrief = ref(false)
const briefOutput = ref('')

const starterPrompt = computed(() =>
  `请先下载并阅读我们实验室的 GPU Deck 技能规范：${origin.value}/api/agent/download/SKILL.md（如无法直接联网访问，我也可以把下载好的 SKILL.md 发给你）。`
  + `请按里面的步骤自己下载 gpudeck_cli.py，然后向我询问一次 GPU Deck 用户名和密码完成登录；`
  + `以后只要我让你查卡或跑实验，你必须严格遵守里面的 5 条铁律：先读并转述公告避开维护窗口 → 查日历找空闲卡 → 跑前先预约贴标签 → 带预约 ID 启动 tmux → 实验结束/报错立刻释放预约！`
)

const examplePrompts = computed(() => [
  '请先按我发你的 SKILL.md 帮我完成 GPU Deck 登录，然后告诉我今天课题组有什么公告、哪台机器有 2 张空闲的 4090？',
  '帮我选 2 张空闲且未来 6 小时没人预约的显卡，贴好「GRPO 消融实验」标签后在 tmux 里启动 python train.py，跑完记得帮我释放预约。',
  '帮我查一下我现在在跑的 GPU 任务和预约，把已经结束的实验从日历上释放掉。',
])

const mcpSnippet = computed(() => JSON.stringify({
  mcpServers: {
    gpudeck: {
      command: 'python3',
      args: ['/path/to/gpudeck_mcp.py'],
      env: {
        GPUDECK_URL: origin.value,
        GPUDECK_TOKEN: freshToken.value || '<填入在「个人免密令牌」生成的 gp_pat_...，或留空改为对话调用 gpudeck_login>',
      },
    },
  },
}, null, 2))

const cliSnippet = computed(() => `# 0. 下载单文件 CLI（零第三方依赖）
curl -sk ${origin.value}/api/agent/download/gpudeck_cli.py -o ~/.gpudeck/gpudeck_cli.py

# 1. 使用账号密码登录（自动缓存到 ~/.gpudeck_session.json 并输出课题组公告）
python3 ~/.gpudeck/gpudeck_cli.py --url ${origin.value} login --user ${store.user?.username || '你的用户名'} --password '<密码>'

# 2. 强制标准流程：读公告与简报 -> 选卡 -> 预约贴标签 -> tmux 启动 -> 巡检 -> 释放
python3 ~/.gpudeck/gpudeck_cli.py brief
python3 ~/.gpudeck/gpudeck_cli.py recommend --count 2 --min-vram 20 --hours 8
python3 ~/.gpudeck/gpudeck_cli.py reserve --host gpu-01 --gpus 0,1 --hours 8 --title "实验名称" --agent codex
python3 ~/.gpudeck/gpudeck_cli.py tmux-launch --host gpu-01 --reservation <ID> --session exp1 --cmd "python train.py"
python3 ~/.gpudeck/gpudeck_cli.py tmux-status --host gpu-01 --session exp1
python3 ~/.gpudeck/gpudeck_cli.py release --id <ID>`)

async function loadTokens() {
  loadingTokens.value = true
  try {
    tokens.value = await get('/api/agent/tokens')
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    loadingTokens.value = false
  }
}

function openNewToken() {
  tokForm.name = 'claude-code'
  tokForm.expires_days = 90
  tokDialog.value = true
}

async function createTok() {
  if (!tokForm.name.trim()) return
  creatingTok.value = true
  try {
    const r = await post('/api/agent/tokens', tokForm)
    freshToken.value = r.token
    tokDialog.value = false
    ElMessage.success('已生成新 Agent 令牌')
    loadTokens()
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    creatingTok.value = false
  }
}

async function revoke(row) {
  try {
    await del(`/api/agent/tokens/${row.id}`)
    ElMessage.success('已吊销')
    loadTokens()
  } catch (e) {
    ElMessage.error(e.message)
  }
}

async function runBrief() {
  testingBrief.value = true
  try {
    const r = await get('/api/agent/brief')
    briefOutput.value = JSON.stringify(r, null, 2)
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    testingBrief.value = false
  }
}

async function copy(txt) {
  try {
    await copyText(txt)
    ElMessage.success('已复制到剪贴板，直接发给 Agent 即可')
  } catch {
    ElMessage.error('复制失败')
  }
}

onMounted(loadTokens)
</script>

<style scoped>
.agent-page { display: flex; flex-direction: column; gap: 16px; }

.starter-hero {
  padding: 20px 22px;
  display: flex;
  flex-direction: column;
  gap: 16px;
  background: linear-gradient(135deg, color-mix(in srgb, var(--accent-primary-soft) 55%, var(--bg-surface)) 0%, var(--bg-surface) 60%);
}
.sh-top { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; flex-wrap: wrap; }
.hero-title { display: flex; align-items: flex-start; gap: 13px; flex: 1; min-width: 320px; }
.title-line { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 4px; }
.hero-title h2 { margin: 0; font-size: 19px; }
.hero-title p { margin: 0; line-height: 1.6; }
.hero-title code, .gs-card code, .cred-tip code, .adv-bar code {
  padding: 1px 5px;
  border-radius: 5px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  font-family: var(--font-mono);
  font-size: 11.5px;
}
.h-ico {
  width: 44px;
  height: 44px;
  border-radius: 13px;
  background: linear-gradient(135deg, #0ea5e9, #10b981);
  color: #fff;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  box-shadow: 0 6px 16px rgba(14, 165, 233, 0.25);
}

.hero-actions { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.primary-dl {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 9px 18px;
  border-radius: 10px;
  background: linear-gradient(135deg, #0ea5e9, #0284c7);
  color: #fff;
  font-size: 13.5px;
  font-weight: 700;
  text-decoration: none;
  box-shadow: 0 6px 14px rgba(14, 165, 233, 0.24);
  transition: transform 0.14s ease, box-shadow 0.14s ease;
}
.primary-dl:hover {
  transform: translateY(-1px);
  box-shadow: 0 8px 18px rgba(14, 165, 233, 0.32);
}

.guide-steps {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}
.gs-card {
  padding: 14px 15px;
  border-radius: 12px;
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.gs-badge {
  align-self: flex-start;
  padding: 2px 9px;
  border-radius: 999px;
  background: var(--accent-primary-soft);
  color: var(--accent-primary);
  font-size: 11px;
  font-weight: 700;
}
.gs-card h4 { margin: 0; font-size: 14.5px; color: var(--text-primary); }
.gs-card p { margin: 0; font-size: 12.5px; color: var(--text-secondary); line-height: 1.55; }

.prompt-bank {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.pb-label { font-size: 12.5px; font-weight: 700; color: var(--text-secondary); }
.pb-chips { display: flex; flex-direction: column; gap: 6px; }
.prompt-chip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  text-align: left;
  padding: 9px 13px;
  border-radius: 10px;
  border: 1px dashed var(--border-accent);
  background: var(--bg-surface);
  color: var(--text-primary);
  font-size: 12.5px;
  cursor: pointer;
  transition: background 0.14s ease, border-color 0.14s ease;
}
.prompt-chip:hover {
  background: var(--accent-primary-soft);
  border-style: solid;
}
.pc-copy {
  padding: 2px 8px;
  border-radius: 6px;
  background: var(--bg-elevated);
  color: var(--accent-primary);
  font-size: 11px;
  font-weight: 700;
  flex-shrink: 0;
}

.cred-tip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  padding: 9px 13px;
  border-radius: 10px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  font-size: 12.5px;
  color: var(--text-secondary);
}

.rules-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 10px;
  padding: 14px 18px 16px;
}
.rule-item {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  padding: 10px 11px;
  border-radius: 10px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
}
.r-num {
  width: 22px;
  height: 22px;
  border-radius: 50%;
  background: var(--accent-idle);
  color: #fff;
  font-size: 11.5px;
  font-weight: 800;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.rule-item b { display: block; font-size: 12.5px; margin-bottom: 2px; color: var(--text-primary); }
.rule-item small { font-size: 11px; color: var(--text-muted); line-height: 1.45; display: block; }

.dl-group { display: flex; gap: 8px; flex-wrap: wrap; }
.dl-btn {
  padding: 5px 11px;
  border-radius: 8px;
  border: 1px solid var(--border-accent);
  background: var(--accent-primary-soft);
  color: var(--accent-primary);
  font-size: 12px;
  font-weight: 600;
  text-decoration: none;
}
.dl-btn:hover { background: var(--accent-primary); color: #fff; }

.adv-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 10px;
  flex-wrap: wrap;
}
.code-box {
  margin: 0;
  padding: 12px 14px;
  border-radius: 10px;
  background: var(--bg-inset);
  border: 1px solid var(--border-subtle);
  font-size: 12px;
  line-height: 1.55;
  overflow: auto;
  max-height: 360px;
  white-space: pre-wrap;
  word-break: break-word;
}
.code-box.tall { max-height: 400px; }
.small { font-size: 12.5px; }
.muted { color: var(--text-muted); }

@media (max-width: 1100px) {
  .rules-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 900px) {
  .guide-steps, .rules-grid { grid-template-columns: 1fr; }
}
</style>
