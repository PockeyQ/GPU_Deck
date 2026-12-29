<template>
  <div class="gate">
    <div class="gate-mesh" aria-hidden="true" />

    <button
      class="theme-switch"
      :title="store.theme === 'dark' ? '切换明亮模式' : '切换夜间模式'"
      @click="toggleTheme"
    >
      <Icon :name="store.theme === 'dark' ? 'sun' : 'moon'" :size="15" />
      <span>{{ store.theme === 'dark' ? '明亮清新' : '夜间护眼' }}</span>
    </button>

    <div class="gate-shell">
      <section class="gate-visual">
        <div class="eyebrow">
          <span class="beacon online pulse" />
          <span>实验室显卡集群 · 内网加密访问</span>
        </div>
        <h1 class="headline">GPU Deck<br /><span>多卡算力可视化看板</span></h1>
        <p class="lead">
          一目了然掌握多台 GPU 节点实时显存、温度与空闲显卡，支持双视图日历预约、Coding Agent 接入、图表趋势分析、Web 终端与家目录文件管理。
        </p>

        <!-- Clean Visual Topology Card -->
        <div class="topo-card">
          <div class="topo-head">
            <span class="topo-title">集群节点拓扑示例</span>
            <span class="pill pill-idle mono">Multi-Node</span>
          </div>
          <div class="topo-rows">
            <div v-for="n in RACK_NODES" :key="n.id" class="topo-row">
              <div class="tr-left">
                <span class="beacon online" />
                <b class="mono">{{ n.id }}</b>
                <span class="tr-spec">{{ n.spec }}</span>
              </div>
              <div class="tr-bars">
                <span
                  v-for="s in n.slots"
                  :key="s"
                  class="tr-chip"
                  :class="s <= n.lit ? 'busy' : 'idle'"
                />
              </div>
            </div>
          </div>
          <div class="topo-legend">
            <span><i class="lg-dot idle" /> 空闲可用</span>
            <span><i class="lg-dot busy" /> 训练运行中</span>
          </div>
        </div>
      </section>

      <section class="gate-form-col">
        <div class="login-card">
          <div class="lc-icon">
            <Icon name="gpu" :size="24" />
          </div>
          <h2>欢迎登录</h2>
          <p class="lc-sub">使用实验室分配的账号进入集群看板</p>

          <el-alert
            v-if="errMsg"
            type="error"
            :title="errMsg"
            show-icon
            :closable="false"
            style="margin-bottom: 16px"
          />

          <el-form label-position="top" @submit.prevent="submit">
            <el-form-item label="用户名">
              <el-input
                v-model="username"
                placeholder="输入用户名"
                size="large"
                autocomplete="username"
                autofocus
              />
            </el-form-item>
            <el-form-item label="密码">
              <el-input
                v-model="password"
                type="password"
                show-password
                placeholder="输入密码"
                size="large"
                autocomplete="current-password"
                @keyup.enter="submit"
              />
            </el-form-item>
            <el-button
              type="primary"
              size="large"
              :loading="loading"
              class="submit-btn"
              @click="submit"
            >
              进入控制台
            </el-button>
          </el-form>

          <div class="lc-foot">
            <span>登录失败限速 5 次 / 5 分钟 · 凭据本地主密钥加密</span>
          </div>
        </div>
      </section>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { post, setToken } from '../api'
import { store, toggleTheme } from '../store'
import Icon from '../components/Icon.vue'

const RACK_NODES = [
  { id: 'gpu-01', spec: '4 × RTX 4090', slots: 4, lit: 2 },
  { id: 'gpu-02', spec: '8 × RTX 4090', slots: 8, lit: 5 },
  { id: 'gpu-03', spec: '4 × A100 80G', slots: 4, lit: 2 },
  { id: 'gpu-04', spec: '2 × H100 80G', slots: 2, lit: 1 },
]

const router = useRouter()
const route = useRoute()
const username = ref('')
const password = ref('')
const loading = ref(false)
const errMsg = ref('')

async function submit() {
  errMsg.value = ''
  if (!username.value.trim() || !password.value) {
    errMsg.value = '请输入用户名和密码'
    return
  }
  loading.value = true
  try {
    const r = await post('/api/auth/login', {
      username: username.value.trim(),
      password: password.value,
    })
    setToken(r.token)
    store.user = r.user
    store.loaded = true
    router.replace(String(route.query.redirect || '/'))
  } catch (e) {
    errMsg.value = e.message || '登录失败，请检查用户名或密码'
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.gate {
  min-height: 100%;
  background: var(--bg-canvas);
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 28px 20px;
  overflow: hidden;
}

.gate-mesh {
  position: absolute;
  inset: 0;
  background:
    radial-gradient(circle at 18% 20%, rgba(14, 165, 233, 0.16), transparent 42%),
    radial-gradient(circle at 82% 16%, rgba(16, 185, 129, 0.14), transparent 40%),
    radial-gradient(circle at 60% 88%, rgba(139, 92, 246, 0.09), transparent 44%);
  pointer-events: none;
}

.theme-switch {
  position: absolute;
  top: 20px;
  right: 22px;
  z-index: 2;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 7px 14px;
  border-radius: 999px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-secondary);
  font-size: 12.5px;
  box-shadow: var(--shadow-card);
  cursor: pointer;
}

.theme-switch:hover {
  color: var(--accent-primary);
  border-color: var(--border-accent);
}

.gate-shell {
  position: relative;
  z-index: 1;
  width: 100%;
  max-width: 1000px;
  display: grid;
  grid-template-columns: 1.15fr 0.85fr;
  gap: 44px;
  align-items: center;
}

.eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 5px 12px;
  border-radius: 999px;
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  font-size: 12px;
  font-weight: 600;
  color: var(--text-secondary);
  margin-bottom: 16px;
  box-shadow: var(--shadow-card);
}

.headline {
  font-family: var(--font-display);
  font-size: 38px;
  line-height: 1.2;
  margin: 0 0 14px;
  color: var(--text-primary);
}

.headline span {
  background: linear-gradient(120deg, #0ea5e9, #10b981);
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
}

.lead {
  margin: 0 0 24px;
  color: var(--text-secondary);
  font-size: 14.5px;
  line-height: 1.7;
  max-width: 480px;
}

.topo-card {
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: 18px;
  padding: 18px 20px;
  box-shadow: var(--shadow-card);
}

.topo-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 12px;
}

.topo-title {
  font-size: 13px;
  font-weight: 700;
  color: var(--text-primary);
}

.topo-rows {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.topo-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 9px 12px;
  border-radius: 11px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
}

.tr-left {
  display: flex;
  align-items: center;
  gap: 9px;
  font-size: 13px;
}

.tr-spec {
  font-size: 12px;
  color: var(--text-muted);
}

.tr-bars {
  display: flex;
  gap: 5px;
}

.tr-chip {
  width: 14px;
  height: 9px;
  border-radius: 4px;
}

.tr-chip.idle {
  background: var(--accent-idle);
  opacity: 0.72;
}

.tr-chip.busy {
  background: var(--accent-primary);
}

.topo-legend {
  display: flex;
  gap: 16px;
  margin-top: 12px;
  font-size: 11.5px;
  color: var(--text-muted);
}

.lg-dot {
  display: inline-block;
  width: 9px;
  height: 9px;
  border-radius: 3px;
  margin-right: 5px;
  vertical-align: middle;
}

.lg-dot.idle { background: var(--accent-idle); opacity: 0.8; }
.lg-dot.busy { background: var(--accent-primary); }

.login-card {
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: 20px;
  padding: 34px 30px 26px;
  box-shadow: var(--shadow-lift);
}

.lc-icon {
  width: 48px;
  height: 48px;
  border-radius: 14px;
  background: linear-gradient(135deg, rgba(14, 165, 233, 0.14), rgba(16, 185, 129, 0.16));
  color: var(--accent-primary);
  display: flex;
  align-items: center;
  justify-content: center;
  margin-bottom: 16px;
}

.login-card h2 {
  margin: 0 0 6px;
  font-size: 22px;
  font-weight: 700;
}

.lc-sub {
  margin: 0 0 22px;
  font-size: 13px;
  color: var(--text-muted);
}

.submit-btn {
  width: 100%;
  margin-top: 6px;
  height: 42px;
  font-weight: 600;
  border-radius: 10px;
}

.lc-foot {
  margin-top: 22px;
  padding-top: 14px;
  border-top: 1px solid var(--border-subtle);
  text-align: center;
  font-size: 11.5px;
  color: var(--text-muted);
}

@media (max-width: 860px) {
  .gate-shell {
    grid-template-columns: 1fr;
    max-width: 420px;
  }
  .gate-visual {
    display: none;
  }
}
</style>
