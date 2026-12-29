<template>
  <div class="creds-page">
    <!-- Top Summary & Batch Actions -->
    <section class="panel">
      <div class="panel-head">
        <div class="panel-title">
          <Icon name="key" :size="16" />
          <span>我的 SSH 凭据管理</span>
          <span class="pill num" :class="configuredCount === rows.length && rows.length ? 'pill-idle' : 'pill-load'">
            已配置 {{ configuredCount }} / {{ rows.length }} 台
          </span>
        </div>
        <div class="head-actions">
          <el-button size="small" type="primary" @click="openBatch">
            <Icon name="layers" :size="14" style="margin-right: 5px" /> 批量配置多台主机
          </el-button>
          <el-button
            size="small"
            :disabled="!configuredCount"
            :loading="testingAll"
            @click="testAll"
          >
            全部测试连接
          </el-button>
          <el-button size="small" :loading="loading" @click="load">刷新</el-button>
        </div>
      </div>

      <div class="cred-note">
        <Icon name="shield" :size="15" />
        <span>
          凭据使用服务器主密钥（Fernet 0600）加密存储，仅用于你本人打开 Web 终端、管理家目录文件与终止自己的 GPU 进程。若多台服务器使用相同账号密码或私钥，可使用「批量配置」一次完成。
        </span>
      </div>

      <el-alert v-if="error" type="error" :title="error" :closable="false" show-icon style="margin: 12px 18px 0" />

      <div class="table-wrap">
        <el-table :data="rows" v-loading="loading" size="default">
          <el-table-column label="服务器" min-width="190">
            <template #default="{ row }">
              <div class="host-cell">
                <span class="beacon" :class="row.status" />
                <div>
                  <div class="hc-top">
                    <b>{{ row.name }}</b>
                    <span class="mono muted small">{{ row.ip }}:{{ row.ssh_port }}</span>
                  </div>
                  <div v-if="row.note" class="muted small">{{ row.note }}</div>
                </div>
              </div>
            </template>
          </el-table-column>

          <el-table-column label="SSH 用户名" width="150">
            <template #default="{ row }">
              <span v-if="row.ssh_user" class="mono"><b>{{ row.ssh_user }}</b></span>
              <span v-else class="muted">未配置</span>
            </template>
          </el-table-column>

          <el-table-column label="认证方式" width="100">
            <template #default="{ row }">
              <span v-if="row.auth_type" class="pill" :class="row.auth_type === 'key' ? 'pill-load' : 'pill-primary'">
                {{ row.auth_type === 'key' ? '私钥' : '密码' }}
              </span>
              <span v-else class="muted">—</span>
            </template>
          </el-table-column>

          <el-table-column label="连通校验" width="175">
            <template #default="{ row }">
              <span v-if="testState[row.id]?.ok === true" class="pill pill-idle">
                ✓ {{ testState[row.id].msg }}
              </span>
              <span v-else-if="testState[row.id]?.ok === false" class="pill pill-hot" :title="testState[row.id].msg">
                ✗ 失败
              </span>
              <span v-else class="muted small">{{ row.updated_at ? fmtTime(row.updated_at) : '未保存' }}</span>
            </template>
          </el-table-column>

          <el-table-column label="操作" width="320" fixed="right">
            <template #default="{ row }">
              <el-button size="small" type="primary" plain @click="openEdit(row)">
                {{ row.has ? '修改' : '填写' }}
              </el-button>
              <el-button size="small" :disabled="!row.has" :loading="testing === row.id" @click="test(row)">
                测试
              </el-button>
              <el-button size="small" :disabled="!row.has" @click="$router.push(`/host/${row.id}/terminal`)">
                终端
              </el-button>
              <el-button size="small" type="danger" plain :disabled="!row.has" @click="remove(row)">
                清除
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <!-- Single Host Edit Dialog -->
    <el-dialog v-model="visible" :title="`${editing?.name} · 配置 SSH 凭据`" width="520px">
      <el-form label-width="90px">
        <el-form-item label="用户名">
          <el-input v-model="form.ssh_user" placeholder="你在这台机器上的 Linux 用户名" />
        </el-form-item>
        <el-form-item label="认证方式">
          <el-radio-group v-model="form.auth_type">
            <el-radio value="password">密码</el-radio>
            <el-radio value="key">SSH 私钥</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="form.auth_type === 'password'" label="密码">
          <el-input v-model="form.secret" type="password" show-password placeholder="输入该机器的 SSH 登录密码" />
        </el-form-item>
        <el-form-item v-else label="私钥内容">
          <el-input
            v-model="form.secret"
            type="textarea"
            :rows="8"
            class="mono"
            placeholder="粘贴私钥全文（-----BEGIN OPENSSH PRIVATE KEY-----），暂不支持带口令私钥"
          />
        </el-form-item>
        <el-form-item>
          <span class="muted small">
            仅用于从平台连接 {{ editing?.ip }}:{{ editing?.ssh_port }}，与本网页登录密码无关。
          </span>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="visible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="save">保存凭据</el-button>
      </template>
    </el-dialog>

    <!-- Batch Apply Dialog -->
    <el-dialog v-model="batchVisible" title="批量配置多台服务器凭据" width="540px">
      <el-form label-width="90px">
        <el-form-item label="目标主机">
          <el-checkbox-group v-model="batchForm.host_ids">
            <el-checkbox v-for="r in rows" :key="r.id" :value="r.id">
              {{ r.name }} ({{ r.ip }})
            </el-checkbox>
          </el-checkbox-group>
        </el-form-item>
        <el-form-item label="SSH 用户名">
          <el-input v-model="batchForm.ssh_user" placeholder="各所选机器共用的用户名" />
        </el-form-item>
        <el-form-item label="认证方式">
          <el-radio-group v-model="batchForm.auth_type">
            <el-radio value="password">密码</el-radio>
            <el-radio value="key">SSH 私钥</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="batchForm.auth_type === 'password'" label="密码">
          <el-input v-model="batchForm.secret" type="password" show-password placeholder="输入共用 SSH 密码" />
        </el-form-item>
        <el-form-item v-else label="私钥内容">
          <el-input
            v-model="batchForm.secret"
            type="textarea"
            :rows="7"
            class="mono"
            placeholder="粘贴私钥全文"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="batchVisible = false">取消</el-button>
        <el-button type="primary" :loading="batchSaving" @click="saveBatch">
          应用到已选 {{ batchForm.host_ids.length }} 台主机
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { del, get, post, put } from '../api'
import { fmtTime } from '../format'
import { refreshHosts } from '../store'
import Icon from '../components/Icon.vue'

const rows = ref([])
const loading = ref(false)
const error = ref('')
const visible = ref(false)
const saving = ref(false)
const testing = ref(null)
const testingAll = ref(false)
const editing = ref(null)
const testState = reactive({})

const form = reactive({ ssh_user: '', auth_type: 'password', secret: '' })
const batchVisible = ref(false)
const batchSaving = ref(false)
const batchForm = reactive({ host_ids: [], ssh_user: '', auth_type: 'password', secret: '' })

const configuredCount = computed(() => rows.value.filter((r) => r.has).length)

async function load() {
  loading.value = true
  error.value = ''
  try {
    const [hosts, creds] = await Promise.all([get('/api/hosts'), get('/api/credentials')])
    const byHost = Object.fromEntries(creds.map((c) => [c.host_id, c]))
    rows.value = hosts.map((h) => {
      const c = byHost[h.id]
      return {
        id: h.id,
        name: h.name,
        ip: h.ip,
        ssh_port: h.ssh_port,
        status: h.status,
        note: h.note,
        has: !!c,
        ssh_user: c?.ssh_user || '',
        auth_type: c?.auth_type || '',
        updated_at: c?.updated_at || null,
      }
    })
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}

function openEdit(row) {
  editing.value = row
  form.ssh_user = row.ssh_user || ''
  form.auth_type = row.auth_type || 'password'
  form.secret = ''
  visible.value = true
}

function openBatch() {
  batchForm.host_ids = rows.value.filter((r) => !r.has).map((r) => r.id)
  if (!batchForm.host_ids.length) batchForm.host_ids = rows.value.map((r) => r.id)
  batchForm.ssh_user = rows.value.find((r) => r.ssh_user)?.ssh_user || ''
  batchForm.auth_type = 'password'
  batchForm.secret = ''
  batchVisible.value = true
}

async function save() {
  if (!form.ssh_user.trim() || !form.secret) {
    ElMessage.warning('请填写完整的用户名和密码/私钥')
    return
  }
  saving.value = true
  try {
    await put(`/api/credentials/${editing.value.id}`, {
      ssh_user: form.ssh_user.trim(),
      auth_type: form.auth_type,
      secret: form.secret,
    })
    ElMessage.success('凭据已保存')
    visible.value = false
    delete testState[editing.value.id]
    await load()
    refreshHosts(true).catch(() => {})
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    saving.value = false
  }
}

async function saveBatch() {
  if (!batchForm.host_ids.length) {
    ElMessage.warning('请至少选择一台主机')
    return
  }
  if (!batchForm.ssh_user.trim() || !batchForm.secret) {
    ElMessage.warning('请填写用户名和密码/私钥')
    return
  }
  batchSaving.value = true
  try {
    const r = await post('/api/credentials/batch', {
      host_ids: batchForm.host_ids,
      ssh_user: batchForm.ssh_user.trim(),
      auth_type: batchForm.auth_type,
      secret: batchForm.secret,
    })
    ElMessage.success(`已成功应用到 ${r.saved_host_ids.length} 台服务器`)
    batchVisible.value = false
    await load()
    refreshHosts(true).catch(() => {})
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    batchSaving.value = false
  }
}

async function test(row, silent = false) {
  testing.value = row.id
  try {
    const r = await post(`/api/credentials/${row.id}/test`)
    testState[row.id] = { ok: r.ok, msg: r.ok ? r.remote_user : r.message || '身份不一致' }
    if (!silent) {
      if (r.ok) ElMessage.success(`${row.name} 连接成功：${r.remote_user}`)
      else ElMessage.warning(r.message || '连接成功但远端身份不一致')
    }
  } catch (e) {
    testState[row.id] = { ok: false, msg: e.message }
    if (!silent) ElMessage.error(`${row.name}: ${e.message}`)
  } finally {
    testing.value = null
  }
}

async function testAll() {
  testingAll.value = true
  const targets = rows.value.filter((r) => r.has)
  await Promise.all(targets.map((r) => test(r, true)))
  const okCnt = targets.filter((r) => testState[r.id]?.ok).length
  ElMessage.info(`连通性测试完成：${okCnt} / ${targets.length} 台通过`)
  testingAll.value = false
}

async function remove(row) {
  try {
    await ElMessageBox.confirm(`清除在 ${row.name} 上保存的 SSH 凭据？`, '确认清除', { type: 'warning' })
    await del(`/api/credentials/${row.id}`)
    delete testState[row.id]
    ElMessage.success('已清除')
    await load()
    refreshHosts(true).catch(() => {})
  } catch (e) {
    if (e !== 'cancel' && e !== 'close' && e?.message) ElMessage.error(e.message)
  }
}

onMounted(load)
</script>

<style scoped>
.creds-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.head-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.cred-note {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  padding: 11px 18px;
  background: var(--bg-elevated);
  border-bottom: 1px solid var(--border-subtle);
  font-size: 12.5px;
  color: var(--text-secondary);
}

.table-wrap {
  padding: 0 0 8px;
}

.host-cell {
  display: flex;
  align-items: flex-start;
  gap: 9px;
}

.host-cell .beacon {
  margin-top: 6px;
}

.hc-top {
  display: flex;
  align-items: baseline;
  gap: 8px;
}

.small { font-size: 11.5px; }
.muted { color: var(--text-muted); }
.mono :deep(textarea) { font-family: var(--font-mono); font-size: 12px; }
</style>
