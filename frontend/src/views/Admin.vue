<template>
  <div class="admin-page">
    <section class="panel">
      <el-tabs v-model="tab" class="admin-tabs">
        <!-- ================= 主机 ================= -->
        <el-tab-pane label="主机节点" name="hosts">
          <div class="tab-bar">
            <el-button type="primary" size="small" @click="openHost(null)">添加主机</el-button>
            <el-button size="small" :loading="collectingAll" @click="collectAll('fast')">
              一键采集全部
            </el-button>
            <el-button size="small" :loading="loadingHosts" @click="loadHosts">刷新</el-button>
            <span class="muted small">采集默认走 observer + sudo -n /usr/local/bin/observer-collect</span>
          </div>

          <el-table :data="hosts" v-loading="loadingHosts" size="small">
            <el-table-column label="主机" width="84">
              <template #default="{ row }">
                <div class="inline-flex">
                  <span class="beacon" :class="row.status" />
                  <b>{{ row.name }}</b>
                </div>
              </template>
            </el-table-column>
            <el-table-column label="地址" width="150">
              <template #default="{ row }"><span class="mono">{{ row.ip }}:{{ row.ssh_port }}</span></template>
            </el-table-column>
            <el-table-column prop="collector_user" label="采集账号" width="84" />
            <el-table-column prop="collect_mode" label="模式" width="58" />
            <el-table-column label="GPU" width="70">
              <template #default="{ row }">
                <span class="num" :style="{ color: row.expected_gpu_count && row.gpu_count < row.expected_gpu_count ? 'var(--accent-hot)' : '' }">
                  {{ row.gpu_count }}<template v-if="row.expected_gpu_count">/{{ row.expected_gpu_count }}</template>
                </span>
              </template>
            </el-table-column>
            <el-table-column label="状态" width="76">
              <template #default="{ row }">
                <span class="pill" :class="row.status === 'online' ? 'pill-idle' : row.status === 'error' ? 'pill-hot' : 'pill-muted'">
                  {{ STATUS_TEXT[row.status] || row.status }}
                </span>
              </template>
            </el-table-column>
            <el-table-column label="主机指纹 (TOFU)" width="155">
              <template #default="{ row }">
                <button
                  class="fp-btn mono"
                  :title="row.host_key_fp || '尚未固定，点击查看变更记录'"
                  @click="openKeyHistory(row)"
                >
                  {{ row.host_key_fp ? row.host_key_fp.slice(0, 15) + '…' : '未固定' }}
                </button>
              </template>
            </el-table-column>
            <el-table-column label="采集 / 探活" width="128">
              <template #default="{ row }">
                <span class="num small muted" :title="row.last_error || row.probe_error || ''">
                  {{ fmtRel(row.last_seen_at) }} / {{ row.last_probe_at ? fmtRel(row.last_probe_at) : '—' }}
                </span>
              </template>
            </el-table-column>
            <el-table-column prop="note" label="备注" min-width="140" show-overflow-tooltip />
            <el-table-column label="启用" width="58">
              <template #default="{ row }">
                <el-switch :model-value="row.enabled" size="small" @change="(v) => toggleHost(row, v)" />
              </template>
            </el-table-column>
            <el-table-column label="操作" width="290" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" size="small" :loading="collecting === row.id + 'fast'" @click="collect(row, 'fast')">采集</el-button>
                <el-button link type="primary" size="small" :loading="collecting === row.id + 'storage'" @click="collect(row, 'storage')">扫描存储</el-button>
                <el-button link type="primary" size="small" @click="openHost(row)">编辑</el-button>
                <el-button link type="warning" size="small" @click="resetKey(row)">重置指纹</el-button>
                <el-button link type="danger" size="small" @click="removeHost(row)">删除</el-button>
              </template>
            </el-table-column>
          </el-table>
          <el-alert v-if="hostErr" type="error" :title="hostErr" :closable="false" style="margin-top: 10px" />
        </el-tab-pane>

        <!-- ================= 用户 ================= -->
        <el-tab-pane label="用户账号" name="users">
          <div class="tab-bar">
            <el-button type="primary" size="small" @click="openUser(null)">添加用户</el-button>
            <el-button size="small" :loading="loadingUsers" @click="loadUsers">刷新</el-button>
            <el-input
              v-model="userSearch"
              size="small"
              clearable
              placeholder="搜索用户名或备注…"
              style="width: 210px"
            />
          </div>

          <el-table :data="filteredUsers" v-loading="loadingUsers" size="small">
            <el-table-column prop="username" label="用户名" width="150">
              <template #default="{ row }"><b class="mono">{{ row.username }}</b></template>
            </el-table-column>
            <el-table-column prop="note" label="备注" min-width="220" show-overflow-tooltip />
            <el-table-column label="角色" width="95">
              <template #default="{ row }">
                <span class="pill" :class="row.is_admin ? 'pill-load' : 'pill-muted'">
                  {{ row.is_admin ? '管理员' : '成员' }}
                </span>
              </template>
            </el-table-column>
            <el-table-column label="状态" width="118">
              <template #default="{ row }">
                <span class="pill" :class="row.is_active ? 'pill-idle' : 'pill-hot'">
                  {{ row.is_active ? '启用' : '停用' }}
                </span>
                <span v-if="row.must_change_password" class="pill pill-load" style="margin-left: 4px">待改密</span>
              </template>
            </el-table-column>
            <el-table-column label="最近登录" width="170">
              <template #default="{ row }"><span class="num muted">{{ row.last_login_at ? fmtTime(row.last_login_at) : '—' }}</span></template>
            </el-table-column>
            <el-table-column label="创建时间" width="170">
              <template #default="{ row }"><span class="num muted">{{ fmtTime(row.created_at) }}</span></template>
            </el-table-column>
            <el-table-column label="操作" width="150" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" size="small" @click="openUser(row)">编辑</el-button>
                <el-button link type="danger" size="small" @click="removeUser(row)">删除</el-button>
              </template>
            </el-table-column>
          </el-table>
          <el-alert v-if="userErr" type="error" :title="userErr" :closable="false" style="margin-top: 10px" />
        </el-tab-pane>

        <!-- ================= 审计 ================= -->
        <el-tab-pane label="审计日志" name="audit">
          <div class="tab-bar">
            <el-select v-model="auditFilter" size="small" clearable placeholder="全部动作" style="width: 170px" @change="loadAudit">
              <el-option
                v-for="(meta, key) in AUDIT_META"
                :key="key"
                :label="`${meta.label} (${key})`"
                :value="key"
              />
            </el-select>
            <el-input
              v-model="auditQuery"
              size="small"
              clearable
              placeholder="搜用户名 / IP / 详情…"
              style="width: 220px"
              @keyup.enter="loadAudit"
              @clear="loadAudit"
            />
            <el-button size="small" type="primary" plain :loading="loadingAudit" @click="loadAudit">查询</el-button>
            <el-button size="small" :disabled="!audit.length" @click="exportAuditCsv">导出 CSV</el-button>
          </div>

          <el-table :data="audit" v-loading="loadingAudit" size="small">
            <el-table-column label="时间" width="170">
              <template #default="{ row }"><span class="num muted">{{ fmtTime(row.ts) }}</span></template>
            </el-table-column>
            <el-table-column prop="username" label="用户" width="120">
              <template #default="{ row }"><span class="mono">{{ row.username || 'system' }}</span></template>
            </el-table-column>
            <el-table-column label="动作" width="155">
              <template #default="{ row }">
                <el-tag :type="AUDIT_META[row.action]?.type || 'info'" size="small" effect="plain">
                  {{ AUDIT_META[row.action]?.label || row.action }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="主机" width="84">
              <template #default="{ row }">
                <span class="mono muted">{{ hostNameById(row.host_id) }}</span>
              </template>
            </el-table-column>
            <el-table-column prop="detail" label="详情" min-width="260" show-overflow-tooltip>
              <template #default="{ row }"><span class="mono small">{{ row.detail || '—' }}</span></template>
            </el-table-column>
            <el-table-column prop="ip" label="来源 IP" width="135">
              <template #default="{ row }"><span class="mono muted">{{ row.ip || '—' }}</span></template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <!-- ================= 系统状态与运维 ================= -->
        <el-tab-pane label="系统健康" name="system">
          <div class="tab-bar">
            <el-button size="small" type="primary" :loading="collectingAll" @click="collectAll('fast')">
              全量快采集
            </el-button>
            <el-button size="small" :loading="collectingStorageAll" @click="collectAll('storage')">
              全量存储扫描
            </el-button>
            <el-button size="small" :loading="rollingUp" @click="runRollupNow">
              立即执行降采样与过期清理
            </el-button>
            <el-button size="small" :loading="loadingStatus" @click="loadStatus">刷新状态</el-button>
          </div>

          <div v-if="sysStatus" class="sys-grid">
            <div class="sys-card">
              <div class="sc-k">采集私钥状态</div>
              <div class="sc-v">
                <span class="pill" :class="sysStatus.collector_key_present ? 'pill-idle' : 'pill-hot'">
                  {{ sysStatus.collector_key_present ? '已就绪' : '私钥缺失' }}
                </span>
              </div>
              <div class="sc-sub mono">{{ sysStatus.collector_key_path }}</div>
            </div>

            <div class="sys-card">
              <div class="sc-k">SQLite 数据库体积</div>
              <div class="sc-v display-num">{{ fmtBytes(sysStatus.db_size_bytes) }}</div>
              <div class="sc-sub num">
                原始采样 {{ sysStatus.counts?.gpu_samples ?? 0 }} 条 · 降采样 {{ sysStatus.counts?.gpu_rollup ?? 0 }} 条
              </div>
            </div>

            <div class="sys-card">
              <div class="sc-k">调度周期配置</div>
              <div class="sc-v num">
                探活 {{ sysStatus.probe_interval }}s · 采集 {{ sysStatus.collect_interval }}s
              </div>
              <div class="sc-sub num">
                存储扫描 {{ Math.round((sysStatus.storage_interval || 0) / 3600) }}h · 原始保留 {{ sysStatus.raw_retention_days }}d / 汇总 {{ sysStatus.rollup_retention_days }}d
              </div>
            </div>

            <div class="sys-card">
              <div class="sc-k">安全暴露面</div>
              <div class="sc-v">
                <span class="pill" :class="sysStatus.enable_docs ? 'pill-load' : 'pill-idle'">
                  {{ sysStatus.enable_docs ? 'Swagger 文档已开启' : 'Swagger 文档已关闭' }}
                </span>
              </div>
              <div class="sc-sub num">
                审计日志 {{ sysStatus.counts?.audit ?? 0 }} 条 · 注册用户 {{ sysStatus.counts?.users ?? 0 }} 人
              </div>
            </div>
          </div>
        </el-tab-pane>

        <!-- ================= 公告与维护窗口 ================= -->
        <el-tab-pane label="公告与维护" name="announcements">
          <div class="tab-bar">
            <el-button type="primary" size="small" @click="openAnn(null)">发布新公告 / 维护窗口</el-button>
            <el-button size="small" :loading="loadingAnns" @click="loadAnns">刷新</el-button>
            <span class="muted small">所有有效公告与维护窗口会同步推送给 Web 看板及接入的 Coding Agent</span>
          </div>
          <el-table :data="announcements" v-loading="loadingAnns" size="small" empty-text="暂无公告">
            <el-table-column label="类型" width="88">
              <template #default="{ row }">
                <span class="pill" :class="row.level === 'maintenance' ? 'pill-hot' : row.level === 'warning' ? 'pill-load' : 'pill-primary'">
                  {{ row.level === 'maintenance' ? '维护窗口' : row.level === 'warning' ? '提醒' : '公告' }}
                </span>
              </template>
            </el-table-column>
            <el-table-column prop="title" label="标题" min-width="150" show-overflow-tooltip />
            <el-table-column prop="content" label="内容" min-width="170" show-overflow-tooltip />
            <el-table-column label="影响节点" width="100">
              <template #default="{ row }">
                <span class="mono small">{{ row.target_host_names?.length ? row.target_host_names.join(', ') : '全集群' }}</span>
              </template>
            </el-table-column>
            <el-table-column label="生效时段" width="178">
              <template #default="{ row }">
                <span class="num small muted">{{ row.start_ts ? fmtShortTime(row.start_ts) : '即时' }} ~ {{ row.end_ts ? fmtShortTime(row.end_ts) : '长期' }}</span>
              </template>
            </el-table-column>
            <el-table-column label="启用" width="66" align="center">
              <template #default="{ row }">
                <el-switch :model-value="row.is_active" size="small" @change="(v) => toggleAnn(row, v)" />
              </template>
            </el-table-column>
            <el-table-column label="操作" width="108">
              <template #default="{ row }">
                <el-button link type="primary" size="small" @click="openAnn(row)">编辑</el-button>
                <el-button link type="danger" size="small" @click="removeAnn(row)">删除</el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <!-- ================= 跨服务器一键开号 ================= -->
        <el-tab-pane label="跨机新增用户" name="provision">
          <div class="prov-wrap">
            <el-alert
              type="info"
              show-icon
              :closable="false"
              title="安全机制：平台不持久化 root 密码。建号操作复用管理员本人在「我的凭据」中为各主机保存的 SSH 账号，并在内存中临时执行 sudo -S useradd，全程写入审计日志。"
              style="margin-bottom: 14px"
            />
            <el-form label-width="140px" style="max-width: 680px">
              <el-form-item label="目标服务器">
                <el-checkbox-group v-model="provForm.host_ids">
                  <el-checkbox v-for="h in hosts" :key="h.id" :value="h.id">
                    {{ h.name }} ({{ h.ip }})
                  </el-checkbox>
                </el-checkbox-group>
              </el-form-item>
              <el-form-item label="Linux 用户名">
                <el-input v-model="provForm.username" placeholder="小写字母/数字/_/-，如 zhangsan" />
              </el-form-item>
              <el-form-item label="初始密码">
                <div style="display: flex; gap: 8px; width: 100%">
                  <el-input v-model="provForm.password" placeholder="至少 8 位" />
                  <el-button @click="genRandomPwd">随机生成</el-button>
                  <el-button v-if="provForm.password" @click="copyPwd">复制</el-button>
                </div>
              </el-form-item>
              <el-form-item label="自定义家目录根">
                <el-input v-model="provForm.home_base" placeholder="留空按各机系统默认 (/home/<用户>)；可填如 /mnt" />
              </el-form-item>
              <el-form-item label="SSH 公钥（可选）">
                <el-input v-model="provForm.ssh_pubkey" placeholder="可选：单行 ssh-ed25519 ... 自动写入 authorized_keys" />
              </el-form-item>
              <el-form-item label="临时 sudo 密码">
                <el-input v-model="provForm.sudo_password_override" type="password" show-password placeholder="若管理员凭据为密码认证可留空自动复用；仅内存使用不落盘" />
              </el-form-item>
              <el-form-item label="同步平台账号">
                <el-checkbox v-model="provForm.create_panel_user">同步创建同名 GPU Deck 账号</el-checkbox>
                <el-checkbox v-if="provForm.create_panel_user" v-model="provForm.panel_must_change_password" style="margin-left: 16px">首次登录强制改密</el-checkbox>
                <el-checkbox v-if="provForm.create_panel_user" v-model="provForm.auto_save_credentials" style="margin-left: 16px">自动帮其绑定各机 SSH 凭据</el-checkbox>
              </el-form-item>
              <el-form-item label="成员备注">
                <el-input v-model="provForm.note" placeholder="如：2026 级硕士生 / 姓名" />
              </el-form-item>
              <el-form-item>
                <el-button type="primary" :loading="provisioning" @click="runProvision">开始批量开号</el-button>
              </el-form-item>
            </el-form>

            <el-table v-if="provResults.length" :data="provResults" size="small" style="margin-top: 14px">
              <el-table-column prop="host_name" label="节点" width="100" />
              <el-table-column label="结果" width="120">
                <template #default="{ row }">
                  <span class="pill" :class="row.ok ? 'pill-idle' : 'pill-hot'">
                    {{ row.ok ? (row.already_existed ? '已存在(已更新密码)' : '创建成功') : '失败' }}
                  </span>
                </template>
              </el-table-column>
              <el-table-column prop="home" label="家目录" width="200">
                <template #default="{ row }"><span class="mono">{{ row.home || '—' }}</span></template>
              </el-table-column>
              <el-table-column prop="error" label="详情 / 错误" min-width="240" />
            </el-table>
          </div>
        </el-tab-pane>
      </el-tabs>
    </section>

    <!-- Announcement Dialog -->
    <el-dialog v-model="annVisible" :title="annForm.id ? '编辑公告' : '发布公告 / 维护窗口'" width="520px">
      <el-form label-width="90px">
        <el-form-item label="类型">
          <el-radio-group v-model="annForm.level">
            <el-radio value="info">普通公告</el-radio>
            <el-radio value="warning">重要提醒</el-radio>
            <el-radio value="maintenance">维护窗口（Agent 自动避开）</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="标题"><el-input v-model="annForm.title" placeholder="例如：周六 14:00 gpu-01 节点重启升级驱动" /></el-form-item>
        <el-form-item label="详细说明"><el-input v-model="annForm.content" type="textarea" :rows="3" /></el-form-item>
        <el-form-item label="涉及节点">
          <el-checkbox-group v-model="annForm.target_host_ids">
            <el-checkbox v-for="h in hosts" :key="h.id" :value="h.id">{{ h.name }}</el-checkbox>
          </el-checkbox-group>
          <div class="muted small">不勾选表示全集群生效</div>
        </el-form-item>
        <el-form-item label="开始时间">
          <el-date-picker v-model="annForm.startDate" type="datetime" clearable placeholder="留空表示立即生效" style="width: 100%" />
        </el-form-item>
        <el-form-item label="结束时间">
          <el-date-picker v-model="annForm.endDate" type="datetime" clearable placeholder="留空表示长期有效" style="width: 100%" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="annVisible = false">取消</el-button>
        <el-button type="primary" :loading="savingAnn" @click="saveAnn">保存发布</el-button>
      </template>
    </el-dialog>

    <!-- Host Dialog -->
    <el-dialog v-model="hostVisible" :title="hostForm.id ? '编辑主机' : '添加主机'" width="480px">
      <el-form label-width="90px">
        <el-form-item label="名称"><el-input v-model="hostForm.name" /></el-form-item>
        <el-form-item label="IP 地址"><el-input v-model="hostForm.ip" /></el-form-item>
        <el-form-item label="SSH 端口"><el-input-number v-model="hostForm.ssh_port" :min="1" :max="65535" /></el-form-item>
        <el-form-item label="采集账号"><el-input v-model="hostForm.collector_user" /></el-form-item>
        <el-form-item label="采集模式">
          <el-radio-group v-model="hostForm.collect_mode">
            <el-radio value="ssh">SSH（远程执行）</el-radio>
            <el-radio value="local">local（本机执行）</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="预期显卡数">
          <el-input-number v-model="hostForm.expected_gpu_count" :min="0" :max="64" placeholder="用于掉卡告警" />
        </el-form-item>
        <el-form-item label="备注"><el-input v-model="hostForm.note" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="hostVisible = false">取消</el-button>
        <el-button type="primary" :loading="savingHost" @click="saveHost">保存</el-button>
      </template>
    </el-dialog>

    <!-- User Dialog -->
    <el-dialog v-model="userVisible" :title="userForm.id ? '编辑用户' : '添加用户'" width="460px">
      <el-form label-width="80px">
        <el-form-item label="用户名">
          <el-input v-model="userForm.username" :disabled="!!userForm.id" placeholder="字母、数字、_ . -" />
        </el-form-item>
        <el-form-item :label="userForm.id ? '新密码' : '密码'">
          <el-input v-model="userForm.password" type="password" show-password :placeholder="userForm.id ? '留空表示不修改' : '至少 8 位'" />
        </el-form-item>
        <el-form-item label="管理员"><el-switch v-model="userForm.is_admin" /></el-form-item>
        <el-form-item v-if="userForm.id" label="启用"><el-switch v-model="userForm.is_active" /></el-form-item>
        <el-form-item label="首次强制改密"><el-switch v-model="userForm.must_change_password" /></el-form-item>
        <el-form-item label="备注"><el-input v-model="userForm.note" placeholder="例如：博士生 / 初始管理员" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="userVisible = false">取消</el-button>
        <el-button type="primary" :loading="savingUser" @click="saveUser">保存</el-button>
      </template>
    </el-dialog>

    <!-- Fingerprint History Drawer -->
    <el-drawer v-model="fpDrawer" :title="`${fpHost?.name || ''} · SSH 主机指纹历史`" size="460px">
      <div v-if="fpHost?.host_key_fp" class="fp-current">
        <div class="muted small">当前固定指纹</div>
        <div class="mono" style="word-break: break-all; margin-top: 4px">{{ fpHost.host_key_fp }}</div>
      </div>
      <el-table :data="fpHistory" v-loading="fpLoading" size="small" empty-text="暂无指纹变更记录">
        <el-table-column label="时间" width="160">
          <template #default="{ row }"><span class="num">{{ fmtTime(row.ts) }}</span></template>
        </el-table-column>
        <el-table-column prop="changed_by" label="操作方" width="95" />
        <el-table-column prop="fingerprint" label="指纹" show-overflow-tooltip>
          <template #default="{ row }"><span class="mono small">{{ row.fingerprint }}</span></template>
        </el-table-column>
      </el-table>
    </el-drawer>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { del, get, patch, post } from '../api'
import { AUDIT_META, copyText, fmtBytes, fmtRel, fmtShortTime, fmtTime, STATUS_TEXT } from '../format'
import { refreshAnnouncements, refreshHosts } from '../store'

const tab = ref('hosts')

// ---------------- hosts ----------------
const hosts = ref([])
const loadingHosts = ref(false)
const hostErr = ref('')
const collecting = ref('')
const collectingAll = ref(false)
const collectingStorageAll = ref(false)
const hostVisible = ref(false)
const savingHost = ref(false)
const hostForm = reactive({
  id: null, name: '', ip: '', ssh_port: 22, collector_user: 'observer',
  collect_mode: 'ssh', expected_gpu_count: null, note: '',
})

const fpDrawer = ref(false)
const fpHost = ref(null)
const fpHistory = ref([])
const fpLoading = ref(false)

function hostNameById(hid) {
  if (!hid) return '—'
  const h = hosts.value.find((x) => x.id === hid)
  return h ? h.name : `#${hid}`
}

async function loadHosts() {
  loadingHosts.value = true
  hostErr.value = ''
  try {
    hosts.value = await get('/api/admin/hosts')
  } catch (e) {
    hostErr.value = e.message
  } finally {
    loadingHosts.value = false
  }
}

function openHost(row) {
  if (row) {
    Object.assign(hostForm, {
      id: row.id, name: row.name, ip: row.ip, ssh_port: row.ssh_port,
      collector_user: row.collector_user, collect_mode: row.collect_mode,
      expected_gpu_count: row.expected_gpu_count ?? null, note: row.note || '',
    })
  } else {
    Object.assign(hostForm, {
      id: null, name: '', ip: '', ssh_port: 22, collector_user: 'observer',
      collect_mode: 'ssh', expected_gpu_count: null, note: '',
    })
  }
  hostVisible.value = true
}

async function saveHost() {
  if (!hostForm.name || !hostForm.ip) {
    ElMessage.warning('请填写名称和 IP')
    return
  }
  savingHost.value = true
  const body = {
    name: hostForm.name.trim(),
    ip: hostForm.ip.trim(),
    ssh_port: Number(hostForm.ssh_port),
    collector_user: hostForm.collector_user.trim() || 'observer',
    collect_mode: hostForm.collect_mode,
    expected_gpu_count: hostForm.expected_gpu_count === '' ? null : hostForm.expected_gpu_count,
    note: hostForm.note || null,
  }
  try {
    if (hostForm.id) await patch(`/api/admin/hosts/${hostForm.id}`, body)
    else await post('/api/admin/hosts', body)
    ElMessage.success('主机已保存')
    hostVisible.value = false
    await loadHosts()
    refreshHosts(true).catch(() => {})
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    savingHost.value = false
  }
}

async function toggleHost(row, v) {
  try {
    await patch(`/api/admin/hosts/${row.id}`, { enabled: v })
    row.enabled = v
    refreshHosts(true).catch(() => {})
  } catch (e) {
    ElMessage.error(e.message)
  }
}

async function collect(row, mode) {
  collecting.value = row.id + mode
  try {
    const r = await post(`/api/admin/hosts/${row.id}/collect`, null, { mode })
    if (r.errors?.length) ElMessage.warning('已采集，但有警告：' + r.errors.join('; '))
    else ElMessage.success('采集完成')
    loadHosts()
    refreshHosts(true).catch(() => {})
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    collecting.value = ''
  }
}

async function collectAll(mode) {
  if (mode === 'storage') collectingStorageAll.value = true
  else collectingAll.value = true
  try {
    const r = await post('/api/admin/collect-all', null, { mode })
    const ok = (r.results || []).filter((x) => x.ok).length
    const tot = (r.results || []).length
    ElMessage.success(`全量${mode === 'storage' ? '存储扫描' : '采集'}完成：${ok}/${tot} 成功`)
    loadHosts()
    loadStatus()
    refreshHosts(true).catch(() => {})
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    collectingAll.value = false
    collectingStorageAll.value = false
  }
}

async function openKeyHistory(row) {
  fpHost.value = row
  fpDrawer.value = true
  fpLoading.value = true
  try {
    fpHistory.value = await get(`/api/admin/hosts/${row.id}/key-history`)
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    fpLoading.value = false
  }
}

async function resetKey(row) {
  try {
    await ElMessageBox.confirm(
      `重置 ${row.name} 的主机指纹？仅在重装系统或确认更换主机密钥后执行。`,
      '重置主机指纹',
      { type: 'warning' }
    )
    await post(`/api/admin/hosts/${row.id}/reset-hostkey`)
    ElMessage.success('已重置，下次连接会重新固定指纹')
    loadHosts()
  } catch (e) {
    if (e !== 'cancel' && e !== 'close' && e?.message) ElMessage.error(e.message)
  }
}

async function removeHost(row) {
  try {
    await ElMessageBox.confirm(`删除主机 ${row.name}？历史采样也会一并清除。`, '删除主机', {
      type: 'warning', confirmButtonClass: 'el-button--danger',
    })
    await del(`/api/admin/hosts/${row.id}`)
    ElMessage.success('已删除')
    loadHosts()
    refreshHosts(true).catch(() => {})
  } catch (e) {
    if (e !== 'cancel' && e !== 'close' && e?.message) ElMessage.error(e.message)
  }
}

// ---------------- users ----------------
const users = ref([])
const loadingUsers = ref(false)
const userErr = ref('')
const userSearch = ref('')
const userVisible = ref(false)
const savingUser = ref(false)
const userForm = reactive({
  id: null, username: '', password: '', is_admin: false, is_active: true, must_change_password: true, note: '',
})

const filteredUsers = computed(() => {
  const q = userSearch.value.trim().toLowerCase()
  if (!q) return users.value
  return users.value.filter((u) =>
    [u.username, u.note].filter(Boolean).join(' ').toLowerCase().includes(q)
  )
})

async function loadUsers() {
  loadingUsers.value = true
  userErr.value = ''
  try {
    users.value = await get('/api/admin/users')
  } catch (e) {
    userErr.value = e.message
  } finally {
    loadingUsers.value = false
  }
}

function openUser(row) {
  if (row) {
    Object.assign(userForm, {
      id: row.id, username: row.username, password: '', is_admin: row.is_admin,
      is_active: row.is_active, must_change_password: !!row.must_change_password, note: row.note || '',
    })
  } else {
    Object.assign(userForm, {
      id: null, username: '', password: '', is_admin: false, is_active: true, must_change_password: true, note: '',
    })
  }
  userVisible.value = true
}

async function saveUser() {
  if (!userForm.id && (!userForm.username || userForm.password.length < 8)) {
    ElMessage.warning('请填写用户名和至少 8 位的密码')
    return
  }
  if (userForm.id && userForm.password && userForm.password.length < 8) {
    ElMessage.warning('新密码至少 8 位')
    return
  }
  savingUser.value = true
  try {
    if (userForm.id) {
      const body = {
        is_admin: userForm.is_admin,
        is_active: userForm.is_active,
        must_change_password: userForm.must_change_password,
        note: userForm.note || null,
      }
      if (userForm.password) body.password = userForm.password
      await patch(`/api/admin/users/${userForm.id}`, body)
    } else {
      await post('/api/admin/users', {
        username: userForm.username.trim(),
        password: userForm.password,
        is_admin: userForm.is_admin,
        must_change_password: userForm.must_change_password,
        note: userForm.note || null,
      })
    }
    ElMessage.success('用户已保存')
    userVisible.value = false
    loadUsers()
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    savingUser.value = false
  }
}

async function removeUser(row) {
  try {
    await ElMessageBox.confirm(`删除用户 ${row.username}？其保存的凭据也会删除。`, '删除用户', {
      type: 'warning', confirmButtonClass: 'el-button--danger',
    })
    await del(`/api/admin/users/${row.id}`)
    ElMessage.success('已删除')
    loadUsers()
  } catch (e) {
    if (e !== 'cancel' && e !== 'close' && e?.message) ElMessage.error(e.message)
  }
}

// ---------------- audit ----------------
const audit = ref([])
const loadingAudit = ref(false)
const auditFilter = ref('')
const auditQuery = ref('')

async function loadAudit() {
  loadingAudit.value = true
  try {
    audit.value = await get('/api/admin/audit', {
      limit: 400,
      action: auditFilter.value || undefined,
      q: auditQuery.value.trim() || undefined,
    })
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    loadingAudit.value = false
  }
}

function exportAuditCsv() {
  const esc = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`
  const header = ['时间', '用户', '动作', '主机ID', '详情', '来源IP'].join(',')
  const lines = audit.value.map((r) =>
    [fmtTime(r.ts), r.username || 'system', r.action, r.host_id ?? '', r.detail ?? '', r.ip ?? ''].map(esc).join(',')
  )
  const blob = new Blob(['\ufeff' + [header, ...lines].join('\n')], { type: 'text/csv;charset=utf-8' })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = `gpupanel-audit-${new Date().toISOString().slice(0, 10)}.csv`
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 15000)
}

// ---------------- system status ----------------
const sysStatus = ref(null)
const loadingStatus = ref(false)
const rollingUp = ref(false)

async function loadStatus() {
  loadingStatus.value = true
  try {
    sysStatus.value = await get('/api/admin/status')
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    loadingStatus.value = false
  }
}

async function runRollupNow() {
  rollingUp.value = true
  try {
    await post('/api/admin/rollup')
    ElMessage.success('降采样与过期清理已执行')
    loadStatus()
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    rollingUp.value = false
  }
}

// ---------------- announcements ----------------
const announcements = ref([])
const loadingAnns = ref(false)
const annVisible = ref(false)
const savingAnn = ref(false)
const annForm = reactive({
  id: null, title: '', content: '', level: 'info', target_host_ids: [], startDate: null, endDate: null,
})

async function loadAnns() {
  loadingAnns.value = true
  try {
    announcements.value = await get('/api/admin/announcements')
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    loadingAnns.value = false
  }
}

function openAnn(row) {
  if (row) {
    Object.assign(annForm, {
      id: row.id,
      title: row.title,
      content: row.content || '',
      level: row.level,
      target_host_ids: row.target_host_ids || [],
      startDate: row.start_ts ? new Date(row.start_ts * 1000) : null,
      endDate: row.end_ts ? new Date(row.end_ts * 1000) : null,
    })
  } else {
    Object.assign(annForm, {
      id: null, title: '', content: '', level: 'info', target_host_ids: [], startDate: null, endDate: null,
    })
  }
  annVisible.value = true
}

async function saveAnn() {
  if (!annForm.title.trim()) {
    ElMessage.warning('请填写公告标题')
    return
  }
  savingAnn.value = true
  const body = {
    title: annForm.title.trim(),
    content: annForm.content.trim(),
    level: annForm.level,
    target_host_ids: annForm.target_host_ids,
    start_ts: annForm.startDate ? Math.floor(new Date(annForm.startDate).getTime() / 1000) : null,
    end_ts: annForm.endDate ? Math.floor(new Date(annForm.endDate).getTime() / 1000) : null,
  }
  try {
    if (annForm.id) await patch(`/api/admin/announcements/${annForm.id}`, body)
    else await post('/api/admin/announcements', body)
    ElMessage.success('公告已保存并同步给全员与 Agent')
    annVisible.value = false
    loadAnns()
    refreshAnnouncements()
    refreshHosts(true).catch(() => {})
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    savingAnn.value = false
  }
}

async function toggleAnn(row, v) {
  try {
    await patch(`/api/admin/announcements/${row.id}`, { is_active: v })
    row.is_active = v
    refreshAnnouncements()
  } catch (e) {
    ElMessage.error(e.message)
  }
}

async function removeAnn(row) {
  try {
    await ElMessageBox.confirm(`删除公告「${row.title}」？`, '删除公告', { type: 'warning' })
    await del(`/api/admin/announcements/${row.id}`)
    ElMessage.success('已删除')
    loadAnns()
    refreshAnnouncements()
  } catch (e) {
    if (e !== 'cancel' && e !== 'close' && e?.message) ElMessage.error(e.message)
  }
}

// ---------------- cross-server OS user provisioning ----------------
const provisioning = ref(false)
const provResults = ref([])
const provForm = reactive({
  host_ids: [],
  username: '',
  password: '',
  home_base: '',
  ssh_pubkey: '',
  sudo_password_override: '',
  create_panel_user: true,
  panel_must_change_password: true,
  auto_save_credentials: true,
  note: '',
})

function genRandomPwd() {
  const chars = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789!@#$%'
  let out = ''
  for (let i = 0; i < 12; i++) out += chars[Math.floor(Math.random() * chars.length)]
  provForm.password = out
}

async function copyPwd() {
  await copyText(provForm.password)
  ElMessage.success('已复制初始密码')
}

async function runProvision() {
  if (!provForm.host_ids.length) {
    ElMessage.warning('请至少选择一台目标服务器')
    return
  }
  if (!provForm.username.trim() || provForm.password.length < 8) {
    ElMessage.warning('请填写合法用户名和至少 8 位密码')
    return
  }
  provisioning.value = true
  provResults.value = []
  try {
    const r = await post('/api/admin/os-users/provision', {
      ...provForm,
      username: provForm.username.trim(),
      home_base: provForm.home_base.trim() || null,
      ssh_pubkey: provForm.ssh_pubkey.trim() || null,
      sudo_password_override: provForm.sudo_password_override || null,
      note: provForm.note.trim() || null,
    })
    provResults.value = r.results || []
    const okCnt = provResults.value.filter((x) => x.ok).length
    ElMessage.success(`批量开号完成：${okCnt}/${provResults.value.length} 台成功` + (r.panel_user_created ? '，已同步建平台账号' : ''))
    loadUsers()
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    provisioning.value = false
  }
}

onMounted(() => {
  loadHosts()
  loadUsers()
  loadAudit()
  loadStatus()
  loadAnns()
})
</script>

<style scoped>
.admin-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.admin-tabs {
  padding: 6px 18px 16px;
}

.tab-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
  flex-wrap: wrap;
}

.inline-flex {
  display: inline-flex;
  align-items: center;
  gap: 7px;
}

.fp-btn {
  border: 1px dashed var(--border-strong);
  background: var(--bg-elevated);
  color: var(--text-secondary);
  padding: 2px 7px;
  border-radius: 6px;
  font-size: 11.5px;
  cursor: pointer;
}

.fp-btn:hover {
  border-color: var(--accent-primary);
  color: var(--accent-primary);
}

.fp-current {
  padding: 10px 12px;
  border-radius: 9px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  margin-bottom: 14px;
  font-size: 12px;
}

.sys-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: 12px;
}

.sys-card {
  padding: 14px 16px;
  border-radius: 11px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.sc-k {
  font-size: 12px;
  color: var(--text-muted);
  font-weight: 600;
}

.sc-v {
  font-size: 18px;
  font-weight: 700;
  color: var(--text-primary);
}

.sc-sub {
  font-size: 11.5px;
  color: var(--text-muted);
  word-break: break-all;
}

.small { font-size: 11.5px; }
.muted { color: var(--text-muted); }
</style>
