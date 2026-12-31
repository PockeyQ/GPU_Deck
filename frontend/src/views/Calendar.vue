<template>
  <div class="cal-page">
    <section class="panel">
      <el-tabs v-model="tab" class="cal-tabs" @tab-change="onTabChange">
        <!-- ==================== TAB 1: 预约与占用日历（全员 & Agent） ==================== -->
        <el-tab-pane label="预约与占用日历" name="upcoming">
          <!-- Toolbar -->
          <div class="bar">
            <el-button type="primary" size="small" @click="openNew()">
              <Icon name="plus" :size="14" style="margin-right: 4px" /> 预约显卡
            </el-button>

            <el-radio-group v-model="viewMode" size="small" @change="loadReservations">
              <el-radio-button value="month">月历格子</el-radio-button>
              <el-radio-button value="week">周时段格子</el-radio-button>
              <el-radio-button value="list">列表</el-radio-button>
            </el-radio-group>

            <div v-if="viewMode !== 'list'" class="nav-group">
              <button class="nav-btn" title="上一周期" @click="shiftPeriod(-1)">‹</button>
              <span class="period-label num">{{ periodTitle }}</span>
              <button class="nav-btn" title="下一周期" @click="shiftPeriod(1)">›</button>
              <button class="nav-today" @click="goToday">今天</button>
            </div>

            <el-select v-model="hostFilter" size="small" clearable placeholder="全部节点" style="width: 108px">
              <el-option v-for="h in store.hosts" :key="h.id" :label="h.name" :value="h.id" />
            </el-select>
            <el-checkbox v-model="onlyMine" size="small" border>仅看我的</el-checkbox>
            <el-checkbox v-model="showFinished" size="small" border @change="loadReservations">含已释放</el-checkbox>
            <div style="flex: 1" />
            <el-button size="small" :loading="loadingRes" @click="loadReservations">刷新</el-button>
          </div>

          <div class="soft-note">
            <Icon name="bot" :size="15" />
            <span>
              本预约日历向全员与 Coding Agent 同步开放：<strong>绿色为他人预约、蓝色为我的预约、琥珀色为维护窗口</strong>。点击任意日期或时段格子即可查看详情或快捷预约。
            </span>
          </div>

          <!-- ================= VIEW A: 月历格子 + 右侧当日详情 ================= -->
          <div v-if="viewMode === 'month'" class="month-layout" v-loading="loadingRes">
            <div class="month-grid-wrap">
              <div class="week-head">
                <span v-for="(wd, idx) in WEEKDAYS" :key="wd" :class="{ wknd: idx >= 5 }">{{ wd }}</span>
              </div>
              <div class="month-cells">
                <div
                  v-for="cell in monthCells"
                  :key="cell.key"
                  class="day-cell"
                  :class="{
                    'other-month': !cell.inMonth,
                    'is-today': cell.isToday,
                    'is-selected': cell.key === selectedDayKey,
                    'is-wknd': cell.isWeekend,
                  }"
                  @click="selectDay(cell)"
                >
                  <div class="dc-top">
                    <span class="dc-num num">{{ cell.day }}</span>
                    <span v-if="cell.maintCount" class="dc-maint" title="当天存在维护窗口">维护</span>
                    <button
                      class="dc-add"
                      title="预约这一天"
                      @click.stop="openNewForDate(cell.date, 9)"
                    >
                      +
                    </button>
                  </div>

                  <div class="dc-events">
                    <div
                      v-for="ev in cell.events.slice(0, 3)"
                      :key="`${cell.key}-${ev.id}`"
                      class="ev-chip"
                      :class="eventChipClass(ev)"
                      :title="`${ev.host_name} GPU ${ev.gpu_indices.join(',')} · ${ev.username} · ${ev.title} (${fmtShortTime(ev.start_ts)} ~ ${fmtShortTime(ev.end_ts)})`"
                      @click.stop="selectDay(cell)"
                    >
                      <div class="ev-r1">
                        <span v-if="ev.source === 'agent'" class="ai-tag">AI</span>
                        <span class="ev-gpu mono">{{ ev.host_name }}·G{{ ev.gpu_indices.join(',') }}</span>
                        <span class="ev-user">{{ ev.username }}</span>
                      </div>
                      <div class="ev-time num">{{ dayTimeLabel(ev, cell.startTs, cell.endTs) }}</div>
                    </div>
                    <div v-if="cell.events.length > 3" class="ev-more num">
                      + 还有 {{ cell.events.length - 3 }} 条预约
                    </div>
                  </div>
                </div>
              </div>
            </div>

            <!-- Selected Day Detail Drawer -->
            <aside class="day-detail">
              <div class="dd-head">
                <div>
                  <div class="dd-date">{{ selectedDayLabel }}</div>
                  <div class="muted tiny">
                    共 {{ selectedDayEvents.length }} 条预约
                    <template v-if="selectedDayMaint.length"> · {{ selectedDayMaint.length }} 条维护通知</template>
                  </div>
                </div>
                <el-button type="primary" size="small" plain @click="openNewForDate(selectedDayObj.date, 9)">
                  + 预约当天
                </el-button>
              </div>

              <!-- Maintenance windows on this day -->
              <div v-for="m in selectedDayMaint" :key="`m-${m.id}`" class="dd-maint">
                <div class="dm-title">⚠ 维护窗口 · {{ m.title }}</div>
                <div class="dm-meta">
                  影响节点：{{ m.target_host_names?.length ? m.target_host_names.join(', ') : '全集群' }}
                </div>
                <div v-if="m.content" class="dm-body">{{ m.content }}</div>
              </div>

              <!-- Reservations on this day -->
              <div v-if="!selectedDayEvents.length" class="dd-empty">
                <Icon name="calendar" :size="26" />
                <div>当天暂无预约，显卡时段空闲</div>
                <el-button size="small" type="primary" @click="openNewForDate(selectedDayObj.date, 9)">
                  立即预约当天显卡
                </el-button>
              </div>

              <div v-else class="dd-list">
                <article
                  v-for="ev in selectedDayEvents"
                  :key="ev.id"
                  class="dd-card"
                  :class="eventChipClass(ev)"
                >
                  <div class="ddc-top">
                    <div class="ddc-badges">
                      <span class="pill pill-primary mono">{{ ev.host_name }} · GPU {{ ev.gpu_indices.join(',') }}</span>
                      <span class="pill" :class="resStatusClass(ev.status)">{{ RES_STATUS[ev.status] || ev.status }}</span>
                    </div>
                    <span class="ddc-user">
                      <b>{{ ev.username }}</b>
                      <span v-if="ev.source === 'agent'" class="pill pill-load tiny-pill">{{ ev.agent_name || 'AI' }}</span>
                    </span>
                  </div>

                  <div class="ddc-title">{{ ev.title }}</div>

                  <div class="ddc-time num">
                    {{ fmtShortTime(ev.start_ts) }} ~ {{ fmtShortTime(ev.end_ts) }}
                  </div>

                  <!-- 24h mini day bar -->
                  <div class="day-bar-wrap" :title="`当天占用：${dayTimeLabel(ev, selectedDayObj.startTs, selectedDayObj.endTs)}`">
                    <div class="day-bar-track">
                      <div class="day-bar-fill" :class="eventChipClass(ev)" :style="dayBarStyle(ev, selectedDayObj.startTs, selectedDayObj.endTs)" />
                    </div>
                    <div class="day-bar-scale num">
                      <span>00</span><span>06</span><span>12</span><span>18</span><span>24</span>
                    </div>
                  </div>

                  <div v-if="ev.tmux_session || ev.note" class="ddc-note mono">
                    <span v-if="ev.tmux_session">tmux: {{ ev.tmux_session }}</span>
                    <span v-if="ev.note">{{ ev.tmux_session ? ' · ' : '' }}{{ ev.note }}</span>
                  </div>

                  <div v-if="(ev.is_mine || isAdmin) && ev.raw_status === 'active'" class="ddc-ops">
                    <el-button link type="primary" size="small" @click="extendRes(ev, 2)">顺延 +2h</el-button>
                    <el-button link type="success" size="small" @click="releaseRes(ev)">提前释放</el-button>
                    <el-button link type="danger" size="small" @click="cancelRes(ev)">取消预约</el-button>
                  </div>
                </article>
              </div>
            </aside>
          </div>

          <!-- ================= VIEW B: 周时段格子（7天 × 4小时网格） ================= -->
          <div v-else-if="viewMode === 'week'" class="week-grid-wrap" v-loading="loadingRes">
            <div class="wg-table">
              <div class="wg-corner">时段 / 日期</div>
              <div
                v-for="d in weekDays"
                :key="d.key"
                class="wg-day-head"
                :class="{ 'is-today': d.isToday }"
              >
                <span class="wg-wd">{{ d.weekday }}</span>
                <span class="wg-md num">{{ d.monthDay }}</span>
                <span v-if="d.maintCount" class="dc-maint">维护</span>
              </div>

              <template v-for="slot in TIME_SLOTS" :key="slot.startHour">
                <div class="wg-slot-label num">
                  <b>{{ slot.label }}</b>
                  <span class="muted tiny">{{ slot.sub }}</span>
                </div>
                <div
                  v-for="d in weekDays"
                  :key="`${d.key}-${slot.startHour}`"
                  class="wg-cell"
                  :class="{ 'is-today-col': d.isToday }"
                  @click="openNewForDate(d.date, slot.startHour)"
                >
                  <div
                    v-for="ev in slotEvents(d, slot)"
                    :key="`${d.key}-${slot.startHour}-${ev.id}`"
                    class="wg-chip"
                    :class="eventChipClass(ev)"
                    :title="`${ev.host_name} GPU ${ev.gpu_indices.join(',')} · ${ev.username} · ${ev.title} (${fmtShortTime(ev.start_ts)} ~ ${fmtShortTime(ev.end_ts)})`"
                    @click.stop="inspectRes(ev)"
                  >
                    <div class="wgc-row1">
                      <span v-if="ev.source === 'agent'" class="ai-tag">AI</span>
                      <b class="mono">{{ ev.host_name }}·G{{ ev.gpu_indices.join(',') }}</b>
                      <span class="wgc-user">{{ ev.username }}</span>
                    </div>
                    <div class="wgc-row2">{{ ev.title }}</div>
                  </div>
                </div>
              </template>
            </div>
          </div>

          <!-- ================= VIEW C: 预约清单表格 ================= -->
          <div v-else>
            <el-table :data="filteredRes" v-loading="loadingRes" size="small" empty-text="当前没有符合条件的预约，点击左上角新建">
              <el-table-column label="节点" width="82">
                <template #default="{ row }"><b class="mono">{{ row.host_name }}</b></template>
              </el-table-column>
              <el-table-column label="卡号" width="115">
                <template #default="{ row }">
                  <span class="pill pill-primary mono">GPU {{ row.gpu_indices.join(',') }}</span>
                </template>
              </el-table-column>
              <el-table-column label="成员" width="135">
                <template #default="{ row }">
                  <span>{{ row.username }}</span>
                  <span v-if="row.source === 'agent'" class="pill pill-load" style="margin-left: 4px">{{ row.agent_name || 'Agent' }}</span>
                </template>
              </el-table-column>
              <el-table-column prop="title" label="任务用途 / 备注" min-width="200">
                <template #default="{ row }">
                  <div><b>{{ row.title }}</b></div>
                  <div v-if="row.tmux_session || row.note" class="muted tiny mono">
                    <span v-if="row.tmux_session">tmux: {{ row.tmux_session }}</span>
                    <span v-if="row.note"> · {{ row.note }}</span>
                  </div>
                </template>
              </el-table-column>
              <el-table-column label="时段" width="210">
                <template #default="{ row }">
                  <span class="num small">{{ fmtShortTime(row.start_ts) }} ~ {{ fmtShortTime(row.end_ts) }}</span>
                </template>
              </el-table-column>
              <el-table-column label="状态" width="88">
                <template #default="{ row }">
                  <span class="pill" :class="resStatusClass(row.status)">{{ RES_STATUS[row.status] || row.status }}</span>
                </template>
              </el-table-column>
              <el-table-column label="操作" width="165">
                <template #default="{ row }">
                  <template v-if="(row.is_mine || isAdmin) && row.raw_status === 'active'">
                    <el-button link type="primary" size="small" @click="extendRes(row, 2)">+2h</el-button>
                    <el-button link type="success" size="small" @click="releaseRes(row)">释放</el-button>
                    <el-button link type="danger" size="small" @click="cancelRes(row)">取消</el-button>
                  </template>
                  <span v-else class="muted small">—</span>
                </template>
              </el-table-column>
            </el-table>
          </div>
        </el-tab-pane>

        <!-- ==================== TAB 2: 历史用卡日历 & 算力周月报（仅管理员） ==================== -->
        <el-tab-pane v-if="isAdmin" label="历史用卡日历 & 算力周月报（管理员）" name="history">
          <div class="bar">
            <el-radio-group v-model="histDays" size="small" @change="onHistRangeChange">
              <el-radio-button :value="1">今天</el-radio-button>
              <el-radio-button :value="3">近 3 天</el-radio-button>
              <el-radio-button :value="7">近 7 天</el-radio-button>
              <el-radio-button :value="14">近 14 天</el-radio-button>
              <el-radio-button :value="30">近 30 天</el-radio-button>
              <el-radio-button :value="90">近 90 天</el-radio-button>
            </el-radio-group>
            <el-select v-model="histHostId" size="small" clearable placeholder="全部节点" style="width: 120px" @change="onHistRangeChange">
              <el-option v-for="h in store.hosts" :key="h.id" :label="h.name" :value="h.id" />
            </el-select>
            <el-button size="small" :loading="loadingHist" @click="loadHistory">刷新统计</el-button>
            <div style="flex: 1" />
            <span class="pill pill-primary num">总计 {{ history.total_gpu_hours }} GPU·小时</span>
            <el-button size="small" :disabled="!history.users_rank?.length" @click="exportHistoryCsv">导出周/月报 CSV</el-button>
          </div>

          <div v-if="history.range_start" class="hist-meta-bar num">
            <span>统计区间：<b>{{ history.range_start }} ~ {{ history.range_end }}</b>（共 {{ history.days }} 天，其中 {{ history.recorded_days ?? 0 }} 天有用卡记录）</span>
            <span v-if="history.first_record_date" class="muted">
              · 系统自 {{ history.first_record_date }} 起开始按小时累计历史账单
            </span>
          </div>

          <!-- Admin Monthly Usage Calendar Grid + Member Ranking -->
          <div class="hist-charts" v-loading="loadingHist">
            <div class="hc-card">
              <div class="hc-head">
                <span class="hc-title">历史用卡月历格子（点击任意日期查当日明细）</span>
                <div class="nav-group compact">
                  <button class="nav-btn" @click="shiftHistMonth(-1)">‹</button>
                  <span class="period-label num">{{ histMonthTitle }}</span>
                  <button class="nav-btn" @click="shiftHistMonth(1)">›</button>
                </div>
              </div>
              <div class="hist-cal-head">
                <span v-for="wd in WEEKDAYS" :key="wd">{{ wd }}</span>
              </div>
              <div class="hist-cal-grid">
                <button
                  v-for="c in histMonthCells"
                  :key="c.key"
                  type="button"
                  class="hc-cell"
                  :class="[
                    `lvl-${c.level}`,
                    { 'other-month': !c.inMonth, 'is-selected': selectedDate === c.key },
                  ]"
                  :title="`${c.key}：累计 ${c.hours} GPU·小时`"
                  @click="selectHistDate(c.key)"
                >
                  <span class="hcc-day num">{{ c.day }}</span>
                  <span v-if="c.hours > 0" class="hcc-val num">{{ c.hours }}h</span>
                </button>
              </div>
            </div>

            <div class="hc-card">
              <div class="hc-title">成员累计 GPU·小时排行（点击柱条筛选该成员明细）</div>
              <EChartBox :option="userHoursOption" :height="255" :empty="!history.users_rank?.length" empty-text="尚无历史用卡累计（采集运行后自动累计）" @chart-click="onUserRankClick" />
            </div>
          </div>

          <div class="hist-charts">
            <div class="hc-card">
              <div class="hc-title">每日全集群算力消耗（{{ history.days || histDays }} 天 · 点击柱条查当日明细）</div>
              <EChartBox :option="dailyBarOption" :height="220" :empty="!history.daily?.length" @chart-click="onDailyClick" />
            </div>
            <div class="hc-card">
              <div class="hc-title">7 × 24 小时忙闲热力图（颜色越深越抢手）</div>
              <EChartBox :option="heatmapOption" :height="220" :empty="!history.total_gpu_hours" />
            </div>
          </div>

          <div class="sub-head detail-head">
            <div class="dh-left">
              <span>
                {{ selectedDate ? `${selectedDate} 逐小时用卡明细` : `近 ${history.days || histDays} 天逐小时用卡明细` }}
              </span>
              <span class="pill pill-muted num">{{ detailRows.length }} 条</span>
              <span v-if="selectedUser" class="pill pill-primary">成员：{{ selectedUser }}</span>
            </div>
            <div class="dh-tools">
              <el-select
                v-model="selectedUser"
                size="small"
                clearable
                placeholder="筛选成员"
                style="width: 130px"
                @change="loadHistoryDetail"
              >
                <el-option
                  v-for="u in history.users_rank || []"
                  :key="u.username"
                  :label="`${u.username} (${u.gpu_hours}h)`"
                  :value="u.username"
                />
              </el-select>
              <el-button v-if="selectedDate || selectedUser" link size="small" type="primary" @click="clearHistFilters">
                清除筛选
              </el-button>
            </div>
          </div>

          <div v-if="detailUserSummary.length" class="day-users-strip">
            <span class="muted small">{{ selectedDate ? `${selectedDate} 成员汇总：` : '当前明细成员汇总：' }}</span>
            <button
              v-for="u in detailUserSummary"
              :key="u.username"
              type="button"
              class="du-chip"
              :class="{ active: selectedUser === u.username }"
              @click="toggleHistUser(u.username)"
            >
              <b>{{ u.username }}</b>
              <span class="num">{{ u.gpu_hours }}h</span>
            </button>
          </div>

          <el-table :data="detailRows" v-loading="loadingDetail" size="small" empty-text="该筛选条件下暂无用卡记录">
            <el-table-column label="日期与时段" width="160">
              <template #default="{ row }">
                <span class="num">{{ row.date }} {{ String(row.hour).padStart(2, '0') }}:00-{{ String((row.hour + 1) % 24).padStart(2, '0') }}:00</span>
              </template>
            </el-table-column>
            <el-table-column prop="host_name" label="节点" width="80">
              <template #default="{ row }"><b class="mono">{{ row.host_name }}</b></template>
            </el-table-column>
            <el-table-column label="显卡" width="185">
              <template #default="{ row }">
                <span class="mono">GPU {{ row.gpu_index }}</span>
                <span class="muted tiny" style="margin-left: 6px">{{ shortGpuName(row.gpu_model) }}</span>
              </template>
            </el-table-column>
            <el-table-column prop="username" label="使用人" width="125">
              <template #default="{ row }">
                <el-link type="primary" :underline="false" @click="toggleHistUser(row.username)">
                  {{ row.username }}
                </el-link>
              </template>
            </el-table-column>
            <el-table-column label="折算卡时" width="100" sortable prop="gpu_hours">
              <template #default="{ row }"><b class="num">{{ row.gpu_hours }} h</b></template>
            </el-table-column>
            <el-table-column label="平均算力" width="100" sortable prop="avg_util">
              <template #default="{ row }"><span class="num">{{ row.avg_util }}%</span></template>
            </el-table-column>
            <el-table-column label="平均显存" width="110" sortable prop="avg_vram">
              <template #default="{ row }"><span class="num">{{ fmtBytes(row.avg_vram) }}</span></template>
            </el-table-column>
          </el-table>
        </el-tab-pane>
      </el-tabs>
    </section>

    <!-- New Reservation Modal -->
    <el-dialog v-model="dialogVisible" title="预约显卡 / 贴占用标签" width="520px">
      <el-form label-width="90px">
        <el-form-item label="目标节点">
          <el-select v-model="form.host_id" style="width: 100%" @change="form.gpu_indices = []">
            <el-option
              v-for="h in store.hosts"
              :key="h.id"
              :label="`${h.name} (${h.ip})${h.in_maintenance ? ' [维护中]' : ''}`"
              :value="h.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="选择显卡">
          <el-checkbox-group v-model="form.gpu_indices">
            <el-checkbox v-for="g in selectedHostGpus" :key="g.index" :value="g.index">
              GPU {{ g.index }} ({{ shortGpuName(g.name) }})
            </el-checkbox>
          </el-checkbox-group>
        </el-form-item>
        <el-form-item label="任务用途">
          <el-input v-model="form.title" placeholder="例如：GRPO 7B 消融实验 / 评测跑分" />
        </el-form-item>
        <el-form-item label="开始时间">
          <el-date-picker
            v-model="form.startDate"
            type="datetime"
            placeholder="默认从现在开始"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item label="预计时长">
          <div class="dur-row">
            <el-input-number v-model="form.duration_hours" :min="0.5" :max="168" :step="1" />
            <span class="muted small">小时</span>
            <button v-for="h in [2, 4, 8, 24, 48]" :key="h" type="button" class="preset-btn" @click="form.duration_hours = h">
              {{ h }}h
            </button>
          </div>
        </el-form-item>
        <el-form-item label="tmux 会话">
          <el-input v-model="form.tmux_session" placeholder="可选，便于关联查看" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.note" placeholder="可选，如可拼卡显存余量 / 联系方式" />
        </el-form-item>
        <el-form-item>
          <el-checkbox v-model="form.force">如与已有预约时间重叠，仍强制添加（拼卡场景）</el-checkbox>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitReservation">确认预约</el-button>
      </template>
    </el-dialog>

    <!-- Inspect Single Reservation Dialog (from Week Grid) -->
    <el-dialog v-model="inspectVisible" title="预约详情" width="440px">
      <div v-if="inspected" class="inspect-box">
        <div class="ddc-badges" style="margin-bottom: 10px">
          <span class="pill pill-primary mono">{{ inspected.host_name }} · GPU {{ inspected.gpu_indices.join(',') }}</span>
          <span class="pill" :class="resStatusClass(inspected.status)">{{ RES_STATUS[inspected.status] || inspected.status }}</span>
          <span v-if="inspected.source === 'agent'" class="pill pill-load">{{ inspected.agent_name || 'AI Agent' }}</span>
        </div>
        <h3 style="margin: 0 0 8px">{{ inspected.title }}</h3>
        <div class="insp-row"><span class="muted">预约成员：</span><b>{{ inspected.username }}</b></div>
        <div class="insp-row"><span class="muted">预约时段：</span><span class="num">{{ fmtShortTime(inspected.start_ts) }} ~ {{ fmtShortTime(inspected.end_ts) }}</span></div>
        <div v-if="inspected.tmux_session" class="insp-row"><span class="muted">tmux 会话：</span><span class="mono">{{ inspected.tmux_session }}</span></div>
        <div v-if="inspected.note" class="insp-row"><span class="muted">备注说明：</span><span>{{ inspected.note }}</span></div>
      </div>
      <template #footer>
        <template v-if="inspected && (inspected.is_mine || isAdmin) && inspected.raw_status === 'active'">
          <el-button size="small" @click="extendRes(inspected, 2); inspectVisible = false">顺延 +2h</el-button>
          <el-button size="small" type="success" @click="releaseRes(inspected); inspectVisible = false">提前释放</el-button>
          <el-button size="small" type="danger" plain @click="cancelRes(inspected); inspectVisible = false">取消预约</el-button>
        </template>
        <el-button size="small" type="primary" @click="inspectVisible = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { del, get, patch, post } from '../api'
import { fmtBytes, fmtShortTime, shortGpuName } from '../format'
import { refreshHosts, store } from '../store'
import EChartBox from '../components/EChartBox.vue'
import Icon from '../components/Icon.vue'

const WEEKDAYS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
const TIME_SLOTS = [
  { startHour: 0, endHour: 4, label: '00:00 - 04:00', sub: '凌晨' },
  { startHour: 4, endHour: 8, label: '04:00 - 08:00', sub: '清晨' },
  { startHour: 8, endHour: 12, label: '08:00 - 12:00', sub: '上午' },
  { startHour: 12, endHour: 16, label: '12:00 - 16:00', sub: '下午' },
  { startHour: 16, endHour: 20, label: '16:00 - 20:00', sub: '傍晚' },
  { startHour: 20, endHour: 24, label: '20:00 - 24:00', sub: '晚间' },
]

const tab = ref('upcoming')
const isAdmin = computed(() => !!store.user?.is_admin)

const viewMode = ref('month') // 'month' | 'week' | 'list'
const cursorDate = ref(new Date())
const selectedDayKey = ref(dateKey(new Date()))

const hostFilter = ref(null)
const onlyMine = ref(false)
const showFinished = ref(false)
const loadingRes = ref(false)
const reservations = ref([])
const announcements = ref([])

const dialogVisible = ref(false)
const saving = ref(false)
const form = reactive({
  host_id: null,
  gpu_indices: [],
  title: '',
  startDate: null,
  duration_hours: 4,
  tmux_session: '',
  note: '',
  force: false,
})

const inspectVisible = ref(false)
const inspected = ref(null)

const RES_STATUS = { active: '进行中', upcoming: '待开始', completed: '已释放', cancelled: '已取消', expired: '已到期' }
function resStatusClass(s) {
  if (s === 'active') return 'pill-idle'
  if (s === 'upcoming') return 'pill-primary'
  if (s === 'completed') return 'pill-muted'
  return 'pill-load'
}

function dateKey(d) {
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

function startOfDay(d) {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate(), 0, 0, 0, 0)
}

function mondayOf(d) {
  const s = startOfDay(d)
  const wd = (s.getDay() + 6) % 7 // Mon=0 .. Sun=6
  s.setDate(s.getDate() - wd)
  return s
}

function hhmm(ts) {
  const d = new Date(ts * 1000)
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
}

function dayTimeLabel(ev, dayStartTs, dayEndTs) {
  const startsBefore = ev.start_ts <= dayStartTs + 60
  const endsAfter = ev.end_ts >= dayEndTs - 60
  if (startsBefore && endsAfter) return '全天'
  if (startsBefore) return `00:00-${hhmm(ev.end_ts)}`
  if (endsAfter) return `${hhmm(ev.start_ts)}-24:00`
  return `${hhmm(ev.start_ts)}-${hhmm(ev.end_ts)}`
}

function dayBarStyle(ev, dayStartTs, dayEndTs) {
  const span = dayEndTs - dayStartTs
  const s = Math.max(ev.start_ts, dayStartTs)
  const e = Math.min(ev.end_ts, dayEndTs)
  const left = ((s - dayStartTs) / span) * 100
  const width = Math.max(3, ((e - s) / span) * 100)
  return { left: `${left.toFixed(1)}%`, width: `${Math.min(100 - left, width).toFixed(1)}%` }
}

function eventChipClass(ev) {
  if (ev.raw_status !== 'active' || ev.status === 'completed' || ev.status === 'expired') return 'done'
  return ev.is_mine ? 'mine' : 'other'
}

const filteredRes = computed(() =>
  reservations.value.filter((r) => {
    if (hostFilter.value && r.host_id !== hostFilter.value) return false
    if (onlyMine.value && !r.is_mine) return false
    return true
  })
)

const maintAnns = computed(() =>
  (announcements.value.length ? announcements.value : store.announcements || []).filter((a) => a.level === 'maintenance')
)

function maintForDay(dayStartTs, dayEndTs) {
  return maintAnns.value.filter((a) => {
    if (hostFilter.value && a.target_host_ids?.length && !a.target_host_ids.includes(hostFilter.value)) return false
    const s = a.start_ts || 0
    const e = a.end_ts || (dayEndTs + 1)
    return s < dayEndTs && e > dayStartTs
  })
}

const periodTitle = computed(() => {
  const d = cursorDate.value
  if (viewMode.value === 'month') {
    return `${d.getFullYear()} 年 ${d.getMonth() + 1} 月`
  }
  const mon = mondayOf(d)
  const sun = new Date(mon)
  sun.setDate(sun.getDate() + 6)
  return `${mon.getMonth() + 1}/${mon.getDate()} ~ ${sun.getMonth() + 1}/${sun.getDate()}`
})

function shiftPeriod(delta) {
  const d = new Date(cursorDate.value)
  if (viewMode.value === 'month') {
    d.setDate(1)
    d.setMonth(d.getMonth() + delta)
  } else {
    d.setDate(d.getDate() + delta * 7)
  }
  cursorDate.value = d
  loadReservations()
}

function goToday() {
  const now = new Date()
  cursorDate.value = now
  selectedDayKey.value = dateKey(now)
  loadReservations()
}

const todayKey = computed(() => dateKey(new Date()))

const monthCells = computed(() => {
  const cur = cursorDate.value
  const firstOfMonth = new Date(cur.getFullYear(), cur.getMonth(), 1)
  const gridStart = mondayOf(firstOfMonth)
  const cells = []
  for (let i = 0; i < 42; i++) {
    const dt = new Date(gridStart)
    dt.setDate(gridStart.getDate() + i)
    const key = dateKey(dt)
    const startTs = dt.getTime() / 1000
    const endTs = startTs + 86400
    const events = filteredRes.value.filter((r) => r.start_ts < endTs && r.end_ts > startTs)
    const maint = maintForDay(startTs, endTs)
    cells.push({
      key,
      date: dt,
      day: dt.getDate(),
      inMonth: dt.getMonth() === cur.getMonth(),
      isToday: key === todayKey.value,
      isWeekend: (dt.getDay() === 0 || dt.getDay() === 6),
      startTs,
      endTs,
      events,
      maintCount: maint.length,
    })
  }
  return cells
})

const selectedDayObj = computed(() => {
  const found = monthCells.value.find((c) => c.key === selectedDayKey.value)
  if (found) return found
  const dt = new Date(selectedDayKey.value + 'T00:00:00')
  const startTs = dt.getTime() / 1000
  return { key: selectedDayKey.value, date: dt, startTs, endTs: startTs + 86400 }
})

const selectedDayLabel = computed(() => {
  const dt = selectedDayObj.value.date
  const wd = WEEKDAYS[(dt.getDay() + 6) % 7]
  return `${dt.getMonth() + 1} 月 ${dt.getDate()} 日（${wd}）`
})

const selectedDayEvents = computed(() => {
  const { startTs, endTs } = selectedDayObj.value
  return filteredRes.value.filter((r) => r.start_ts < endTs && r.end_ts > startTs)
})

const selectedDayMaint = computed(() => {
  const { startTs, endTs } = selectedDayObj.value
  return maintForDay(startTs, endTs)
})

function selectDay(cell) {
  selectedDayKey.value = cell.key
}

const weekDays = computed(() => {
  const mon = mondayOf(cursorDate.value)
  const out = []
  for (let i = 0; i < 7; i++) {
    const dt = new Date(mon)
    dt.setDate(mon.getDate() + i)
    const key = dateKey(dt)
    const startTs = dt.getTime() / 1000
    const endTs = startTs + 86400
    out.push({
      key,
      date: dt,
      weekday: WEEKDAYS[i],
      monthDay: `${dt.getMonth() + 1}/${dt.getDate()}`,
      isToday: key === todayKey.value,
      startTs,
      endTs,
      maintCount: maintForDay(startTs, endTs).length,
    })
  }
  return out
})

function slotEvents(dayObj, slot) {
  const s = dayObj.startTs + slot.startHour * 3600
  const e = dayObj.startTs + slot.endHour * 3600
  return filteredRes.value.filter((r) => r.start_ts < e && r.end_ts > s)
}

function inspectRes(ev) {
  inspected.value = ev
  inspectVisible.value = true
}

const selectedHostGpus = computed(() => {
  const h = store.hosts.find((x) => x.id === form.host_id)
  if (!h) return []
  const gs = h.snapshot?.gpus || []
  if (gs.length) return gs
  const cnt = h.gpu_count || h.expected_gpu_count || 1
  return Array.from({ length: cnt }, (_, i) => ({ index: i, name: 'GPU' }))
})

function openNew(hostId = null) {
  form.host_id = hostId || hostFilter.value || store.hosts[0]?.id || null
  form.gpu_indices = []
  form.title = ''
  form.startDate = new Date()
  form.duration_hours = 4
  form.tmux_session = ''
  form.note = ''
  form.force = false
  dialogVisible.value = true
}

function openNewForDate(dt, hour = 9) {
  const start = new Date(dt.getFullYear(), dt.getMonth(), dt.getDate(), hour, 0, 0)
  const now = new Date()
  form.host_id = hostFilter.value || store.hosts[0]?.id || null
  form.gpu_indices = []
  form.title = ''
  form.startDate = start.getTime() < now.getTime() && dateKey(start) === todayKey.value ? now : start
  form.duration_hours = 4
  form.tmux_session = ''
  form.note = ''
  form.force = false
  dialogVisible.value = true
}

async function submitReservation() {
  if (!form.host_id || !form.gpu_indices.length || !form.title.trim()) {
    ElMessage.warning('请选择节点、至少一张 GPU 并填写任务用途')
    return
  }
  saving.value = true
  try {
    const startTs = form.startDate ? form.startDate.getTime() / 1000 : Date.now() / 1000
    const res = await post('/api/calendar/reservations', {
      host_id: form.host_id,
      gpu_indices: form.gpu_indices,
      title: form.title.trim(),
      start_ts: startTs,
      duration_hours: form.duration_hours,
      tmux_session: form.tmux_session.trim() || null,
      note: form.note.trim() || null,
      force: form.force,
    })
    if (res.warnings?.length) {
      ElMessage.warning(res.warnings.join('；'))
    } else {
      ElMessage.success('已贴上日历预约标签')
    }
    dialogVisible.value = false
    selectedDayKey.value = dateKey(new Date(startTs * 1000))
    loadReservations()
    refreshHosts(true).catch(() => {})
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    saving.value = false
  }
}

async function extendRes(row, hours) {
  try {
    await patch(`/api/calendar/reservations/${row.id}`, { extend_hours: hours })
    ElMessage.success(`已延长 ${hours} 小时`)
    loadReservations()
  } catch (e) {
    ElMessage.error(e.message)
  }
}

async function releaseRes(row) {
  try {
    await post(`/api/calendar/reservations/${row.id}/release`, {})
    ElMessage.success('已提前释放预约')
    loadReservations()
    refreshHosts(true).catch(() => {})
  } catch (e) {
    ElMessage.error(e.message)
  }
}

async function cancelRes(row) {
  try {
    await ElMessageBox.confirm(`确认取消预约「${row.title}」？`, '取消预约', { type: 'warning' })
    await del(`/api/calendar/reservations/${row.id}`)
    ElMessage.success('已取消预约')
    loadReservations()
    refreshHosts(true).catch(() => {})
  } catch (e) {
    if (e !== 'cancel' && e !== 'close' && e?.message) ElMessage.error(e.message)
  }
}

async function loadReservations() {
  loadingRes.value = true
  try {
    let sinceTs
    let untilTs
    if (viewMode.value === 'month') {
      const cells = monthCells.value
      sinceTs = cells[0].startTs
      untilTs = cells[cells.length - 1].endTs
    } else if (viewMode.value === 'week') {
      const days = weekDays.value
      sinceTs = days[0].startTs
      untilTs = days[days.length - 1].endTs
    } else {
      const now = Date.now() / 1000
      sinceTs = now - (showFinished.value ? 14 * 86400 : 3600)
      untilTs = now + 30 * 86400
    }
    const r = await get(
      `/api/calendar/reservations?since_ts=${Math.floor(sinceTs)}&until_ts=${Math.ceil(untilTs)}&include_finished=${showFinished.value ? 'true' : 'false'}`
    )
    reservations.value = r.reservations || []
    announcements.value = r.announcements || []
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    loadingRes.value = false
  }
}

/* ==================== TAB 2: 历史统计（管理员） ==================== */
const histDays = ref(7)
const histHostId = ref(null)
const histMonthCursor = ref(new Date())
const loadingHist = ref(false)
const loadingDetail = ref(false)
const selectedDate = ref('')
const selectedUser = ref('')
const history = ref({ total_gpu_hours: 0, users_rank: [], daily: [], heatmap: [], hourly_detail: [] })
const detailRows = ref([])
const detailUserSummary = ref([])

const histMonthTitle = computed(() => {
  const d = histMonthCursor.value
  return `${d.getFullYear()}年${d.getMonth() + 1}月`
})

function shiftHistMonth(delta) {
  const d = new Date(histMonthCursor.value)
  d.setDate(1)
  d.setMonth(d.getMonth() + delta)
  histMonthCursor.value = d
}

const histDailyMap = computed(() => {
  const m = {}
  for (const row of history.value.daily || []) {
    m[row.date] = Number(row.gpu_hours || 0)
  }
  return m
})

const histMonthCells = computed(() => {
  const cur = histMonthCursor.value
  const first = new Date(cur.getFullYear(), cur.getMonth(), 1)
  const start = mondayOf(first)
  const vals = Object.values(histDailyMap.value)
  const maxH = Math.max(1, ...vals)
  const out = []
  for (let i = 0; i < 42; i++) {
    const dt = new Date(start)
    dt.setDate(start.getDate() + i)
    const key = dateKey(dt)
    const hours = Number((histDailyMap.value[key] || 0).toFixed(1))
    let level = 0
    if (hours > 0) {
      const ratio = hours / maxH
      level = ratio > 0.75 ? 4 : ratio > 0.45 ? 3 : ratio > 0.2 ? 2 : 1
    }
    out.push({
      key,
      day: dt.getDate(),
      inMonth: dt.getMonth() === cur.getMonth(),
      hours,
      level,
    })
  }
  return out
})

async function loadHistory() {
  if (!isAdmin.value) return
  loadingHist.value = true
  try {
    const q = new URLSearchParams({ days: String(histDays.value) })
    if (histHostId.value) q.set('host_id', String(histHostId.value))
    const r = await get(`/api/calendar/history?${q.toString()}`)
    history.value = r
    if (selectedDate.value || selectedUser.value) {
      await loadHistoryDetail()
    } else {
      detailRows.value = r.hourly_detail || r.recent_hours || []
      detailUserSummary.value = (r.users_rank || []).slice(0, 12).map((u) => ({
        username: u.username,
        gpu_hours: u.gpu_hours,
      }))
    }
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    loadingHist.value = false
  }
}

async function loadHistoryDetail() {
  if (!isAdmin.value) return
  loadingDetail.value = true
  try {
    const q = new URLSearchParams({ days: String(histDays.value), limit: '500' })
    if (histHostId.value) q.set('host_id', String(histHostId.value))
    if (selectedDate.value) q.set('date', selectedDate.value)
    if (selectedUser.value) q.set('username', selectedUser.value)
    const r = await get(`/api/calendar/history/detail?${q.toString()}`)
    detailRows.value = r.items || []
    detailUserSummary.value = r.user_summary || []
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    loadingDetail.value = false
  }
}

function onHistRangeChange() {
  selectedDate.value = ''
  loadHistory()
}

function selectHistDate(d) {
  selectedDate.value = selectedDate.value === d ? '' : d
  loadHistoryDetail()
}

function toggleHistUser(uname) {
  selectedUser.value = selectedUser.value === uname ? '' : uname
  loadHistoryDetail()
}

function clearHistFilters() {
  selectedDate.value = ''
  selectedUser.value = ''
  loadHistoryDetail()
}

function onTabChange(name) {
  if (name === 'history') loadHistory()
}

function onDailyClick(params) {
  if (!params?.name) return
  selectHistDate(params.name)
}

function onUserRankClick(params) {
  if (!params?.name) return
  toggleHistUser(params.name)
}

const userHoursOption = computed(() => {
  const dark = store.theme === 'dark'
  const textSub = dark ? '#8A9BB5' : '#64748B'
  const gridLine = dark ? 'rgba(52,74,112,0.4)' : 'rgba(203,213,225,0.6)'
  const items = (history.value.users_rank || []).slice(0, 10).reverse()
  return {
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    grid: { left: 78, right: 48, top: 10, bottom: 24 },
    xAxis: { type: 'value', axisLabel: { color: textSub, fontSize: 11, formatter: '{value}h' }, splitLine: { lineStyle: { color: gridLine, type: 'dashed' } } },
    yAxis: { type: 'category', data: items.map((u) => u.username), axisLabel: { color: dark ? '#E8EEF7' : '#1E293B', fontWeight: 600, fontSize: 12 }, axisTick: { show: false } },
    series: [{
      name: 'GPU·小时',
      type: 'bar',
      barMaxWidth: 18,
      label: { show: true, position: 'right', color: textSub, fontSize: 11, formatter: '{c}h' },
      data: items.map((u) => ({
        value: u.gpu_hours,
        itemStyle: {
          color: u.username === selectedUser.value ? '#F59E0B' : '#0EA5E9',
          borderRadius: [0, 7, 7, 0],
        },
      })),
    }],
  }
})

const dailyBarOption = computed(() => {
  const dark = store.theme === 'dark'
  const textSub = dark ? '#8A9BB5' : '#64748B'
  const gridLine = dark ? 'rgba(52,74,112,0.4)' : 'rgba(203,213,225,0.6)'
  const ds = history.value.daily || []
  return {
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    grid: { left: 42, right: 16, top: 16, bottom: 26 },
    xAxis: { type: 'category', data: ds.map((d) => d.date), axisLabel: { color: textSub, fontSize: 11, formatter: (v) => v.slice(5) } },
    yAxis: { type: 'value', axisLabel: { color: textSub, fontSize: 11, formatter: '{value}h' }, splitLine: { lineStyle: { color: gridLine, type: 'dashed' } } },
    series: [{
      name: 'GPU·小时',
      type: 'bar',
      barMaxWidth: 24,
      data: ds.map((d) => ({
        value: d.gpu_hours,
        itemStyle: { color: d.date === selectedDate.value ? '#F59E0B' : '#10B981', borderRadius: [6, 6, 0, 0] },
      })),
    }],
  }
})

const heatmapOption = computed(() => {
  const dark = store.theme === 'dark'
  const textSub = dark ? '#8A9BB5' : '#64748B'
  const days = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
  const hours = Array.from({ length: 24 }, (_, i) => `${i}时`)
  const raw = history.value.heatmap || []
  const maxVal = Math.max(1, ...raw.map((x) => x[2]))
  return {
    tooltip: {
      position: 'top',
      formatter: (p) => `${days[p.value[1]]} ${p.value[0]}:00 · 累计 <b>${p.value[2]}</b> GPU·h`,
    },
    grid: { left: 48, right: 18, top: 12, bottom: 52 },
    xAxis: { type: 'category', data: hours, splitArea: { show: true }, axisLabel: { color: textSub, fontSize: 10.5 } },
    yAxis: { type: 'category', data: days, splitArea: { show: true }, axisLabel: { color: textSub, fontSize: 11 } },
    visualMap: {
      min: 0,
      max: maxVal,
      orient: 'horizontal',
      left: 'center',
      bottom: 2,
      itemWidth: 10,
      itemHeight: 110,
      textStyle: { color: textSub, fontSize: 10.5 },
      inRange: {
        color: dark
          ? ['#162235', '#0C4A6E', '#0284C7', '#10B981', '#F59E0B']
          : ['#F0F9FF', '#BAE6FD', '#38BDF8', '#10B981', '#F59E0B'],
      },
    },
    series: [{ type: 'heatmap', data: raw }],
  }
})

function exportHistoryCsv() {
  const esc = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`
  const head = ['成员', '累计GPU小时', '平均算力%', '活跃天数', '涉及节点', '各卡型明细'].join(',')
  const lines = (history.value.users_rank || []).map((u) =>
    [u.username, u.gpu_hours, u.avg_util, u.active_days, (u.hosts || []).join('/'), JSON.stringify(u.by_model || {})].map(esc).join(',')
  )
  const blob = new Blob(['\ufeff' + [head, ...lines].join('\n')], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `gpu-usage-${histDays.value}d-${new Date().toISOString().slice(0, 10)}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

onMounted(loadReservations)
</script>

<style scoped>
.cal-page { display: flex; flex-direction: column; gap: 16px; }
.cal-tabs { padding: 10px 18px 18px; }
.bar { display: flex; align-items: center; gap: 7px; margin-bottom: 12px; flex-wrap: wrap; }

.nav-group {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 6px;
  border-radius: 9px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
}
.nav-group.compact { padding: 1px 4px; }
.nav-btn {
  width: 24px;
  height: 24px;
  border-radius: 6px;
  border: none;
  background: transparent;
  color: var(--text-primary);
  font-size: 16px;
  line-height: 1;
  cursor: pointer;
}
.nav-btn:hover { background: var(--bg-hover); color: var(--accent-primary); }
.period-label { font-size: 13px; font-weight: 700; padding: 0 6px; color: var(--text-primary); }
.nav-today {
  padding: 2px 8px;
  border-radius: 6px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-secondary);
  font-size: 11.5px;
  cursor: pointer;
}
.nav-today:hover { border-color: var(--accent-primary); color: var(--accent-primary); }

.soft-note {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 9px 13px;
  border-radius: 10px;
  background: var(--accent-primary-soft);
  border: 1px solid var(--border-accent);
  color: var(--text-secondary);
  font-size: 12.5px;
  margin-bottom: 14px;
}

/* ==================== MONTH CALENDAR GRID ==================== */
.month-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 336px;
  gap: 16px;
  align-items: start;
}

.month-grid-wrap {
  border: 1px solid var(--border-subtle);
  border-radius: 12px;
  overflow: hidden;
  background: var(--bg-surface);
}

.week-head {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
  background: var(--bg-elevated);
  border-bottom: 1px solid var(--border-subtle);
}
.week-head span {
  text-align: center;
  padding: 8px 4px;
  font-size: 12px;
  font-weight: 700;
  color: var(--text-secondary);
}
.week-head span.wknd { color: var(--accent-primary); }

.month-cells {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
}

.day-cell {
  min-height: 108px;
  padding: 6px 6px 8px;
  border-right: 1px solid var(--border-subtle);
  border-bottom: 1px solid var(--border-subtle);
  display: flex;
  flex-direction: column;
  gap: 4px;
  cursor: pointer;
  background: var(--bg-surface);
  transition: background 0.14s ease;
}
.day-cell:nth-child(7n) { border-right: none; }
.day-cell.is-wknd { background: color-mix(in srgb, var(--bg-elevated) 45%, var(--bg-surface)); }
.day-cell.other-month { opacity: 0.48; }
.day-cell:hover { background: var(--bg-hover); }
.day-cell.is-selected {
  background: color-mix(in srgb, var(--accent-primary-soft) 55%, var(--bg-surface));
  box-shadow: inset 0 0 0 2px var(--accent-primary);
}

.dc-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 4px;
}
.dc-num {
  width: 24px;
  height: 24px;
  border-radius: 50%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 12.5px;
  font-weight: 700;
  color: var(--text-primary);
}
.day-cell.is-today .dc-num {
  background: var(--accent-primary);
  color: #fff;
}
.dc-maint {
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--accent-load-soft);
  color: var(--accent-load);
  font-size: 10px;
  font-weight: 700;
  white-space: nowrap;
  flex-shrink: 0;
}
.dc-add {
  width: 20px;
  height: 20px;
  border-radius: 6px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--text-muted);
  font-size: 14px;
  line-height: 1;
  cursor: pointer;
  opacity: 0;
  transition: opacity 0.14s ease;
}
.day-cell:hover .dc-add,
.day-cell.is-selected .dc-add { opacity: 1; }
.dc-add:hover {
  border-color: var(--accent-primary);
  background: var(--accent-primary-soft);
  color: var(--accent-primary);
}

.dc-events { display: flex; flex-direction: column; gap: 3px; min-width: 0; }

.ev-chip {
  display: flex;
  flex-direction: column;
  gap: 1px;
  padding: 3px 5px;
  border-radius: 5px;
  font-size: 10.5px;
  line-height: 1.25;
  overflow: hidden;
  border-left: 3px solid transparent;
}
.ev-r1 {
  display: flex;
  align-items: center;
  gap: 3px;
  min-width: 0;
  white-space: nowrap;
}
.ev-chip.mine {
  background: rgba(14, 165, 233, 0.13);
  border-left-color: #0ea5e9;
  color: var(--text-primary);
}
.ev-chip.other {
  background: rgba(16, 185, 129, 0.13);
  border-left-color: #10b981;
  color: var(--text-primary);
}
.ev-chip.done {
  background: var(--bg-elevated);
  border-left-color: var(--text-faint);
  color: var(--text-muted);
  text-decoration: line-through;
}

.ai-tag {
  padding: 0 3px;
  border-radius: 3px;
  background: #0ea5e9;
  color: #fff;
  font-size: 9px;
  font-weight: 800;
  flex-shrink: 0;
}
.ev-time { color: var(--text-secondary); font-size: 10px; flex-shrink: 0; }
.ev-gpu { font-weight: 700; color: var(--text-primary); flex-shrink: 0; }
.ev-user { overflow: hidden; text-overflow: ellipsis; color: var(--text-secondary); }
.ev-more {
  font-size: 10.5px;
  font-weight: 600;
  color: var(--accent-primary);
  padding-left: 4px;
}

/* ==================== RIGHT DAY DETAIL PANEL ==================== */
.day-detail {
  border: 1px solid var(--border-subtle);
  border-radius: 12px;
  background: var(--bg-surface);
  padding: 14px;
  display: flex;
  flex-direction: column;
  gap: 12px;
  max-height: 690px;
  overflow-y: auto;
}
.dd-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--border-subtle);
}
.dd-date { font-size: 15px; font-weight: 700; color: var(--text-primary); }

.dd-maint {
  padding: 9px 11px;
  border-radius: 9px;
  background: var(--accent-load-soft);
  border: 1px solid color-mix(in srgb, var(--accent-load) 35%, transparent);
  font-size: 12px;
}
.dm-title { font-weight: 700; color: var(--accent-load); margin-bottom: 2px; }
.dm-meta { font-size: 11px; color: var(--text-secondary); }
.dm-body { margin-top: 4px; font-size: 11.5px; color: var(--text-primary); }

.dd-empty {
  padding: 36px 12px;
  text-align: center;
  color: var(--text-muted);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  font-size: 13px;
}

.dd-list { display: flex; flex-direction: column; gap: 10px; }
.dd-card {
  padding: 11px 12px;
  border-radius: 10px;
  border: 1px solid var(--border-subtle);
  border-left: 4px solid var(--accent-idle);
  background: var(--bg-elevated);
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.dd-card.mine { border-left-color: #0ea5e9; }
.dd-card.other { border-left-color: #10b981; }
.dd-card.done { border-left-color: var(--text-faint); opacity: 0.72; }

.ddc-top { display: flex; align-items: center; justify-content: space-between; gap: 6px; flex-wrap: wrap; }
.ddc-badges { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; }
.ddc-user { display: inline-flex; align-items: center; gap: 4px; font-size: 12px; }
.tiny-pill { font-size: 10px; padding: 0 6px; }
.ddc-title { font-size: 13.5px; font-weight: 700; color: var(--text-primary); }
.ddc-time { font-size: 11.5px; color: var(--text-secondary); }

.day-bar-wrap { margin-top: 2px; }
.day-bar-track {
  position: relative;
  height: 7px;
  border-radius: 99px;
  background: var(--bg-inset);
  overflow: hidden;
}
.day-bar-fill { position: absolute; top: 0; bottom: 0; border-radius: 99px; }
.day-bar-fill.mine { background: #0ea5e9; }
.day-bar-fill.other { background: #10b981; }
.day-bar-fill.done { background: var(--text-faint); }
.day-bar-scale {
  display: flex;
  justify-content: space-between;
  font-size: 9.5px;
  color: var(--text-faint);
  margin-top: 2px;
}
.ddc-note { font-size: 11px; color: var(--text-muted); word-break: break-all; }
.ddc-ops { display: flex; gap: 10px; padding-top: 4px; border-top: 1px dashed var(--border-subtle); }

/* ==================== WEEK TIME-SLOT GRID ==================== */
.week-grid-wrap {
  border: 1px solid var(--border-subtle);
  border-radius: 12px;
  overflow-x: auto;
  background: var(--bg-surface);
}
.wg-table {
  display: grid;
  grid-template-columns: 116px repeat(7, minmax(122px, 1fr));
  min-width: 970px;
}
.wg-corner {
  padding: 10px 8px;
  font-size: 11.5px;
  font-weight: 700;
  color: var(--text-muted);
  background: var(--bg-elevated);
  border-right: 1px solid var(--border-subtle);
  border-bottom: 1px solid var(--border-subtle);
  display: flex;
  align-items: center;
  justify-content: center;
}
.wg-day-head {
  padding: 8px 6px;
  background: var(--bg-elevated);
  border-right: 1px solid var(--border-subtle);
  border-bottom: 1px solid var(--border-subtle);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
}
.wg-day-head.is-today {
  background: var(--accent-primary-soft);
  color: var(--accent-primary);
}
.wg-wd { font-size: 12px; font-weight: 700; }
.wg-md { font-size: 11.5px; color: var(--text-secondary); }
.wg-day-head.is-today .wg-md { color: var(--accent-primary); font-weight: 700; }

.wg-slot-label {
  padding: 10px 8px;
  background: var(--bg-elevated);
  border-right: 1px solid var(--border-subtle);
  border-bottom: 1px solid var(--border-subtle);
  display: flex;
  flex-direction: column;
  justify-content: center;
  font-size: 11.5px;
}
.wg-cell {
  min-height: 78px;
  padding: 5px;
  border-right: 1px solid var(--border-subtle);
  border-bottom: 1px solid var(--border-subtle);
  display: flex;
  flex-direction: column;
  gap: 4px;
  cursor: pointer;
}
.wg-cell:hover { background: var(--bg-hover); }
.wg-cell.is-today-col { background: color-mix(in srgb, var(--accent-primary-soft) 24%, var(--bg-surface)); }

.wg-chip {
  padding: 4px 6px;
  border-radius: 6px;
  font-size: 11px;
  border-left: 3px solid transparent;
  cursor: pointer;
}
.wg-chip.mine { background: rgba(14, 165, 233, 0.14); border-left-color: #0ea5e9; }
.wg-chip.other { background: rgba(16, 185, 129, 0.14); border-left-color: #10b981; }
.wg-chip.done { background: var(--bg-elevated); border-left-color: var(--text-faint); opacity: 0.7; }
.wgc-row1 { display: flex; align-items: center; gap: 4px; font-size: 10.5px; white-space: nowrap; overflow: hidden; }
.wgc-user { color: var(--text-secondary); margin-left: auto; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 64px; }
.wgc-row2 { font-size: 11px; color: var(--text-primary); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

/* ==================== TAB 2: ADMIN HISTORY GRID ==================== */
.hist-meta-bar {
  margin-bottom: 12px;
  padding: 7px 12px;
  border-radius: 9px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  font-size: 12px;
  color: var(--text-secondary);
}

.detail-head {
  flex-wrap: wrap;
  gap: 8px;
}
.dh-left, .dh-tools {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.day-users-strip {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.du-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 9px;
  border-radius: 999px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-primary);
  font-size: 11.5px;
  cursor: pointer;
}
.du-chip:hover { border-color: var(--accent-primary); color: var(--accent-primary); }
.du-chip.active {
  background: var(--accent-primary);
  border-color: var(--accent-primary);
  color: #fff;
}

.hist-charts {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px;
  margin-bottom: 14px;
}
.hc-card {
  border: 1px solid var(--border-subtle);
  border-radius: 12px;
  padding: 12px 14px;
  background: var(--bg-surface);
}
.hc-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 8px; flex-wrap: wrap; }
.hc-title { font-size: 13px; font-weight: 700; color: var(--text-primary); margin-bottom: 6px; }
.hc-head .hc-title { margin-bottom: 0; }

.hist-cal-head {
  display: grid;
  grid-template-columns: repeat(7, 1fr);
  gap: 4px;
  margin-bottom: 4px;
  text-align: center;
  font-size: 11px;
  font-weight: 600;
  color: var(--text-muted);
}
.hist-cal-grid {
  display: grid;
  grid-template-columns: repeat(7, 1fr);
  gap: 4px;
}
.hc-cell {
  height: 36px;
  border-radius: 7px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  padding: 2px;
  transition: transform 0.1s ease;
}
.hc-cell:hover { transform: translateY(-1px); border-color: var(--accent-primary); }
.hc-cell.other-month { opacity: 0.35; }
.hc-cell.is-selected { box-shadow: 0 0 0 2px #f59e0b; border-color: #f59e0b; }
.hc-cell.lvl-1 { background: #e0f2fe; border-color: #bae6fd; }
.hc-cell.lvl-2 { background: #bae6fd; border-color: #7dd3fc; }
.hc-cell.lvl-3 { background: #34d399; border-color: #10b981; color: #fff; }
.hc-cell.lvl-4 { background: #0ea5e9; border-color: #0284c7; color: #fff; }
html.dark .hc-cell.lvl-1 { background: #0c4a6e; border-color: #0369a1; }
html.dark .hc-cell.lvl-2 { background: #0369a1; border-color: #0284c7; }
html.dark .hc-cell.lvl-3 { background: #059669; border-color: #10b981; }
html.dark .hc-cell.lvl-4 { background: #0284c7; border-color: #38bdf8; }
.hcc-day { font-size: 11px; font-weight: 700; line-height: 1.1; }
.hcc-val { font-size: 9.5px; opacity: 0.9; line-height: 1.1; }

.sub-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 13px;
  font-weight: 700;
  margin: 12px 0 8px;
}

.dur-row { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.preset-btn {
  padding: 3px 9px;
  border-radius: 7px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-secondary);
  font-size: 12px;
  cursor: pointer;
}
.preset-btn:hover { border-color: var(--accent-primary); color: var(--accent-primary); }
.insp-row { font-size: 13px; margin-bottom: 6px; }
.small { font-size: 12px; }
.tiny { font-size: 11px; }
.muted { color: var(--text-muted); }

@media (max-width: 1140px) {
  .month-layout { grid-template-columns: 1fr; }
  .day-detail { max-height: none; }
}
@media (max-width: 960px) {
  .hist-charts { grid-template-columns: 1fr; }
}
</style>
