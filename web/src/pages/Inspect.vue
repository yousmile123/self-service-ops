<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">巡检中心</div>
        <div class="page-subtitle">
          {{ view === 'list' ? '历史巡检记录与结果下载 · 点「开始巡检」再选设备执行' : '选择设备 → 选择脚本 → 执行巡检 → 导出数据' }}
        </div>
      </div>
      <div class="head-actions">
        <el-button :icon="Files" @click="goScriptLib">巡检脚本库</el-button>
        <el-button v-if="view === 'list'" type="primary" :icon="Plus" @click="startNew">开始巡检</el-button>
        <el-button v-else @click="backToList">返回巡检记录</el-button>
      </div>
    </div>

    <!-- 巡检向导：点「开始巡检」后才出现，默认不显示设备选择 -->
    <div v-if="view === 'wizard'" class="page-card wizard-card">
      <WizardSteps :steps="wizardSteps" :active="step" @jump="s => step = s" />

      <div class="wizard-body">
        <!-- 第一步：选择设备 -->
        <div v-show="step === 0">
          <div class="step-head">
            <div>
              <div class="step-title">第一步 · 选择巡检设备</div>
              <div class="step-tip">勾选本次要巡检的设备；可搜索并按角色、厂商筛选</div>
            </div>
            <div class="step-counter">已选 <b>{{ selectedDevices.length }}</b> 台</div>
          </div>
          <div class="filter-bar">
            <el-input v-model="deviceKeyword" placeholder="搜索设备名称 / 管理IP" clearable style="width:240px" />
            <el-select v-model="deviceRole" placeholder="全部角色" clearable style="width:140px">
              <el-option v-for="r in roles" :key="r" :label="r" :value="r" />
            </el-select>
            <el-select v-model="deviceVendor" placeholder="全部厂商" clearable style="width:140px">
              <el-option v-for="v in vendors" :key="v" :label="v" :value="v" />
            </el-select>
            <el-checkbox v-model="onlyManaged" style="margin-left:4px">仅纳管设备</el-checkbox>
            <el-button link type="primary" @click="deviceTableRef?.clearSelection()">清空选择</el-button>
          </div>
          <el-table ref="deviceTableRef" :data="filteredDevices" size="small" max-height="340"
                    row-key="id" @selection-change="v => selectedDevices = v">
            <template #empty>
              <div class="empty-block" style="height:220px">
                暂无设备，请先到
                <el-button link type="primary" style="margin:0 4px" @click="goAssets">资源管理</el-button>
                添加或导入设备
              </div>
            </template>
            <el-table-column type="selection" width="45" reserve-selection />
            <el-table-column prop="name" label="设备名称" min-width="150" />
            <el-table-column prop="mgmt_ip" label="管理IP" width="130" />
            <el-table-column prop="vendor" label="厂商" width="90" />
            <el-table-column prop="role" label="角色" width="90" />
            <el-table-column label="纳管" width="80">
              <template #default="{ row }">
                <el-tag :type="row.credential_id || row.managed ? 'success' : 'info'" size="small">
                  {{ row.credential_id || row.managed ? '已纳管' : '仅台账' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="在线状态" width="90">
              <template #default="{ row }"><StatusTag :status="row.online || 'unknown'" /></template>
            </el-table-column>
            <el-table-column prop="biz_system" label="业务系统" width="130">
              <template #default="{ row }">{{ row.biz_system || '—' }}</template>
            </el-table-column>
          </el-table>
          <div class="table-note">共 {{ filteredDevices.length }} 台设备，已选 {{ selectedDevices.length }} 台。仅台账设备无凭证时，巡检将记为“不可达”。</div>
        </div>

        <!-- 第二步：选择巡检脚本 -->
        <div v-show="step === 1">
          <div class="step-head">
            <div>
              <div class="step-title">第二步 · 选择巡检脚本</div>
              <div class="step-tip">每个脚本 = 一组采集命令 + 判定规则；可用模板一键载入常用组合</div>
            </div>
            <div class="step-counter">已选 <b>{{ selectedItems.length }}</b> 项 · 共 <b>{{ totalCommands }}</b> 条命令</div>
          </div>
          <div class="filter-bar">
            <el-select v-model="tplPick" placeholder="选择模板快捷载入脚本" clearable style="width:240px">
              <el-option v-for="t in tpls" :key="t.id" :label="`${t.name} (${t.item_count} 项)`" :value="t.id" />
            </el-select>
            <el-button @click="loadTplItems">载入脚本</el-button>
            <el-input v-model="itemKeyword" placeholder="搜索脚本名称" clearable style="width:200px" />
            <el-select v-model="itemCategory" placeholder="全部分类" clearable style="width:140px">
              <el-option v-for="c in categories" :key="c" :label="c" :value="c" />
            </el-select>
            <el-button link type="primary" @click="itemTableRef?.clearSelection()">清空选择</el-button>
            <el-button link type="primary" @click="goScriptLib">管理脚本</el-button>
          </div>
          <el-table ref="itemTableRef" :data="filteredItems" size="small" max-height="340"
                    row-key="id" @selection-change="v => selectedItems = v">
            <el-table-column type="selection" width="45" reserve-selection />
            <el-table-column type="expand">
              <template #default="{ row }">
                <div class="cmd-preview">
                  <div class="cmd-line" v-for="(cmd, idx) in row.cmds" :key="idx">
                    <span class="cmd-no">{{ idx + 1 }}</span><code>{{ cmd }}</code>
                  </div>
                  <div class="judge-line">判定规则：{{ row.judge_desc }}</div>
                </div>
              </template>
            </el-table-column>
            <el-table-column prop="name" label="巡检脚本" min-width="180" />
            <el-table-column label="分类" width="110">
              <template #default="{ row }">
                <el-tag :type="categoryType(row.category)" size="small">{{ categoryLabel(row.category) }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="cmd_count" label="命令数" width="80" />
            <el-table-column prop="judge_desc" label="判定规则" min-width="230" />
            <el-table-column prop="description" label="说明" min-width="220" />
          </el-table>
          <div class="table-note">展开行可查看完整采集命令。巡检时会把所选脚本合并为一次 SSH 会话顺序执行。</div>
        </div>

        <!-- 第三步：开始巡检 -->
        <div v-show="step === 2">
          <div class="step-head">
            <div>
              <div class="step-title">第三步 · 确认并开始巡检</div>
              <div class="step-tip">确认范围与脚本后提交作业，执行结果实时刷新</div>
            </div>
          </div>
          <el-row :gutter="16">
            <el-col :span="12">
              <div class="confirm-box">
                <div class="confirm-title">巡检设备 · {{ selectedDevices.length }} 台</div>
                <div class="chip-list">
                  <el-tag v-for="d in selectedDevices" :key="d.id" size="small" effect="plain">
                    {{ d.name }} ({{ d.mgmt_ip }})
                  </el-tag>
                  <span v-if="!selectedDevices.length" class="empty-hint">未选择设备</span>
                </div>
              </div>
            </el-col>
            <el-col :span="12">
              <div class="confirm-box">
                <div class="confirm-title">巡检脚本 · {{ selectedItems.length }} 项</div>
                <div class="chip-list">
                  <el-tag v-for="i in selectedItems" :key="i.id" size="small" effect="plain" type="success">
                    {{ i.name }}
                  </el-tag>
                  <span v-if="!selectedItems.length" class="empty-hint">未选择脚本</span>
                </div>
              </div>
            </el-col>
          </el-row>
          <div class="run-control">
            <div class="run-control-item">
              <span class="run-label">并发数</span>
              <el-input-number v-model="concurrency" :min="1" :max="30" size="small" :disabled="runState !== 'idle'" />
            </div>
            <el-button v-if="runState === 'idle'" type="primary" @click="submitRun">开始巡检</el-button>
            <el-button v-else-if="runState === 'running'" type="primary" loading>巡检执行中</el-button>
            <el-button v-else type="success" @click="step = 3">查看巡检结果</el-button>
          </div>
          <div v-if="runState !== 'idle'" class="progress-box">
            <div class="progress-line">
              <span>批次 #{{ currentRunId }} · {{ runState === 'running' ? '采集中，结果实时刷新…' : '巡检已完成' }}</span>
              <span>{{ progress }}%</span>
            </div>
            <el-progress :percentage="progress" :status="runState === 'done' ? 'success' : null"
                         :show-text="false" :stroke-width="8" />
          </div>
        </div>

        <!-- 第四步：导出巡检数据 -->
        <div v-show="step === 3">
          <div class="step-head">
            <div>
              <div class="step-title">第四步 · 查看并导出巡检数据</div>
              <div class="step-tip">四态汇总与完整明细；Excel 含汇总、明细、异常清单三个工作表</div>
            </div>
            <div v-if="detail" class="step-actions">
              <el-button type="primary" @click="exportData">导出 Excel</el-button>
              <el-button :icon="Files" title="每台设备一个 .txt，内容为设备原始回显，可直接交给厂商报告系统"
                       @click="exportZip(currentRunId)">下载 ZIP 包</el-button>
              <el-button @click="openReport">查看 HTML 报告</el-button>
            </div>
          </div>
          <template v-if="detail">
            <div class="kpi-row" style="grid-template-columns:repeat(4,1fr)">
              <div class="kpi-card"><div class="k-label">正常</div><div class="k-value state-normal">{{ detail.normal }}</div></div>
              <div class="kpi-card"><div class="k-label">关注</div><div class="k-value state-attention">{{ detail.attention }}</div></div>
              <div class="kpi-card"><div class="k-label">异常</div><div class="k-value state-abnormal">{{ detail.abnormal }}</div></div>
              <div class="kpi-card"><div class="k-label">不可达</div><div class="k-value state-unreachable">{{ detail.unreachable }}</div></div>
            </div>
            <div class="result-meta">
              批次 #{{ detail.id }} · 操作人 {{ detail.operator || '—' }} ·
              设备 {{ detail.devices?.length || 0 }} 台 · 脚本 {{ detail.items?.length || 0 }} 项 ·
              开始 {{ formatTime(detail.created_at) }}
            </div>
            <el-table :data="detail.results" size="small" max-height="330" style="width:100%">
              <el-table-column prop="device_name" label="设备" width="140" />
              <el-table-column prop="item_name" label="巡检脚本" width="170" />
              <el-table-column label="状态" width="90">
                <template #default="{ row }"><StatusTag :status="row.state" /></template>
              </el-table-column>
              <el-table-column prop="value" label="实测值" width="150" />
              <el-table-column prop="message" label="判定说明" min-width="240" />
              <el-table-column label="劣化" width="70">
                <template #default="{ row }"><el-tag v-if="row.degraded" type="danger" size="small">劣化</el-tag><span v-else>—</span></template>
              </el-table-column>
              <el-table-column label="原始回显" width="90" fixed="right">
                <template #default="{ row }">
                  <el-button link type="primary" size="small" @click="viewRaw(row)">查看</el-button>
                </template>
              </el-table-column>
            </el-table>
          </template>
          <div v-else class="empty-block">请先完成巡检，或点右上角「返回巡检记录」挑一批历史批次查看</div>
        </div>
      </div>

      <div class="wizard-actions">
        <el-button v-if="step > 0 && step < 3" @click="step--">上一步</el-button>
        <el-button v-if="step === 0" type="primary" :disabled="!selectedDevices.length" @click="step = 1">
          下一步：选择巡检脚本
        </el-button>
        <el-button v-else-if="step === 1" type="primary" :disabled="!selectedItems.length" @click="step = 2">
          下一步：确认并开始
        </el-button>
        <!-- 第三步跑完（正常会自动进第四步，这里兜底）：直接给「完成」回巡检记录 -->
        <template v-else-if="step === 2 && runState === 'done'">
          <el-button type="primary" @click="step = 3">查看巡检结果</el-button>
          <el-button :icon="CircleCheck" @click="finishWizard">完成，返回巡检记录</el-button>
        </template>
        <!-- 最后一步是终点：不叫「上一步」，点「完成」直接回巡检记录列表 -->
        <el-button v-else-if="step === 3" type="primary" :icon="CircleCheck" @click="finishWizard">
          完成，返回巡检记录
        </el-button>
      </div>
    </div>

    <div v-else class="page-card list-card">
      <!-- 默认视图：只有历史巡检记录，可查看结果 / 下载 Excel；不显示任何设备 -->
      <div class="list-head">
        <div>
          <div class="section-title" style="margin:0">巡检记录</div>
          <div class="list-sub">共 {{ total }} 批 · 点任意批次查看结果与明细，或直接下载该批 Excel / ZIP（每设备一个纯回显文本）</div>
        </div>
        <el-button size="small" :icon="Refresh" @click="loadRuns">刷新</el-button>
      </div>
      <el-table :data="runs" size="small" class="list-table" highlight-current-row max-height="560"
                @row-click="viewHistory">
        <el-table-column prop="id" label="#" width="65" />
        <el-table-column label="状态" width="105">
          <template #default="{ row }"><StatusTag :status="row.status" /></template>
        </el-table-column>
        <el-table-column prop="total" label="设备数" width="90" />
        <el-table-column label="正常" width="80">
          <template #default="{ row }"><span class="state-normal">{{ row.normal }}</span></template>
        </el-table-column>
        <el-table-column label="关注" width="80">
          <template #default="{ row }"><span class="state-attention">{{ row.attention }}</span></template>
        </el-table-column>
        <el-table-column label="异常" width="80">
          <template #default="{ row }"><span class="state-abnormal">{{ row.abnormal }}</span></template>
        </el-table-column>
        <el-table-column label="不可达" width="90">
          <template #default="{ row }"><span class="state-unreachable">{{ row.unreachable }}</span></template>
        </el-table-column>
        <el-table-column label="创建时间" width="170">
          <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="320" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click.stop="viewHistory(row)">查看结果</el-button>
            <el-button link type="success" size="small" @click.stop="exportRun(row)">下载 Excel</el-button>
            <el-button link type="success" size="small" @click.stop="exportZip(row.id)">下载 ZIP</el-button>
            <el-button link type="danger" size="small" :icon="Delete" @click.stop="removeRun(row)">删除</el-button>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="还没有巡检记录，点右上角「开始巡检」执行第一批" :image-size="80" />
        </template>
      </el-table>
      <el-pagination v-model:current-page="page" :page-size="20" :total="total" class="list-pager"
                     layout="total, prev, pager, next" @change="loadRuns" />
    </div>

    <!-- 单项原始回显：巡检结果背后的设备真实输出 -->
    <el-dialog v-model="rawVisible" :title="`原始回显 · ${rawRow?.device_name || ''} / ${rawRow?.item_name || ''}`"               width="820px" top="6vh" append-to-body>
      <div v-if="rawRow" class="result-meta" style="margin-bottom:10px">
        实测值：<b>{{ rawRow.value || '—' }}</b> · 判定：{{ rawRow.message || '—' }}
      </div>
      <div class="code-block" style="max-height:60vh">{{ rawRow?.raw || '（无回显）' }}</div>
      <template #footer>
        <el-button @click="rawVisible = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, nextTick } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Files, Plus, Refresh, Delete, CircleCheck } from '@element-plus/icons-vue'
import { api, getToken } from '../api'
import StatusTag from '../components/StatusTag.vue'
import WizardSteps from '../components/WizardSteps.vue'

// 向导步骤：宽度由内容决定，不拉满整行
const wizardSteps = computed(() => [
  { title: '选择设备', description: `已选 ${selectedDevices.value.length} 台` },
  { title: '选择巡检脚本', description: `已选 ${selectedItems.value.length} 项` },
  { title: '开始巡检', description: runStateText.value },
  { title: '导出巡检数据', description: 'Excel / ZIP 文本包' },
])

// 巡检脚本本质上就是模板，统一在模板中心维护
function goScriptLib() {
  window.location.hash = '#/templates?mode=script'
}

// list = 只看历史记录（默认）；wizard = 选设备执行巡检（点「开始巡检」才进）
const view = ref<'list' | 'wizard'>('list')
const step = ref(0)
const runs = ref<any[]>([])
const rawVisible = ref(false)
const rawRow = ref<any>(null)
const total = ref(0)
const page = ref(1)
const detail = ref<any>(null)
const devices = ref<any[]>([])
const items = ref<any[]>([])
const tpls = ref<any[]>([])
const selectedDevices = ref<any[]>([])
const selectedItems = ref<any[]>([])
const deviceTableRef = ref<any>(null)
const itemTableRef = ref<any>(null)
const deviceKeyword = ref('')
const deviceRole = ref('')
const deviceVendor = ref('')
const onlyManaged = ref(false)
const itemKeyword = ref('')
const itemCategory = ref('')
const tplPick = ref<number | null>(null)
const concurrency = ref(10)
const currentRunId = ref<number | null>(null)
const runState = ref<'idle' | 'running' | 'done'>('idle')

let listTimer: number | undefined
let runTimer: number | undefined

const roles = computed(() => [...new Set(devices.value.map(d => d.role).filter(Boolean))] as string[])
const vendors = computed(() => [...new Set(devices.value.map(d => d.vendor).filter(Boolean))] as string[])
const categories = computed(() => [...new Set(items.value.map(i => i.category).filter(Boolean))] as string[])
const filteredDevices = computed(() => devices.value.filter(d => {
  const kw = deviceKeyword.value.trim().toLowerCase()
  return (!kw || `${d.name} ${d.mgmt_ip}`.toLowerCase().includes(kw))
    && (!deviceRole.value || d.role === deviceRole.value)
    && (!deviceVendor.value || d.vendor === deviceVendor.value)
    && (!onlyManaged.value || !!(d.credential_id || d.managed))
}))
const filteredItems = computed(() => items.value.filter(i => {
  const kw = itemKeyword.value.trim().toLowerCase()
  return (!kw || i.name.toLowerCase().includes(kw))
    && (!itemCategory.value || i.category === itemCategory.value)
}))
const totalCommands = computed(() => selectedItems.value.reduce((n, i) => n + (i.cmd_count || 0), 0))
const progress = computed(() => {
  if (runState.value === 'done') return 100
  if (!detail.value || !currentRunId.value) return 0
  const expect = Math.max(1, selectedDevices.value.length * selectedItems.value.length)
  return Math.min(99, Math.round(100 * (detail.value.results?.length || 0) / expect))
})
const runStateText = computed(() => {
  if (runState.value === 'running') return '采集中…'
  if (runState.value === 'done') return '已完成'
  return '待执行'
})

function goAssets() { window.location.hash = '#/assets' }
function formatTime(t: string) { return t ? t.replace('T', ' ').slice(0, 19) : '—' }
function categoryLabel(c: string) {
  return { health: '健康状态', interface: '接口链路', compliance: '合规检查' }[c] || c
}
function categoryType(c: string) {
  return ({ health: 'primary', interface: 'warning', compliance: 'success' } as Record<string, string>)[c] || 'info'
}

async function loadRuns() {
  const res = await api.get(`/api/inspect/runs?page=${page.value}&size=20`)
  runs.value = res.items
  total.value = res.total
}

/** 点「开始巡检」才进入向导：默认页面只有历史记录，不显示设备。 */
function startNew() {
  resetWizard()
}

/** 退出向导，回到历史记录列表。 */
function backToList() {
  stopRunPolling()
  view.value = 'list'
  loadRuns()
}

/** 第四步点「完成」：回巡检记录列表，刚跑完的这批就在最上面。 */
function finishWizard() {
  backToList()
  ElMessage.success('已返回巡检记录，本次批次在最上方')
}

async function loadTplItems() {
  if (!tplPick.value) return
  const tpl = tpls.value.find(t => t.id === tplPick.value)
  if (!tpl) return
  await nextTick()
  itemTableRef.value?.clearSelection()
  for (const row of items.value) {
    if ((tpl.item_ids || []).includes(row.id)) itemTableRef.value?.toggleRowSelection(row, true)
  }
  ElMessage.success(`已载入模板脚本：${tpl.name}`)
}

async function submitRun() {
  if (!selectedDevices.value.length || !selectedItems.value.length) {
    ElMessage.warning('请先选择设备与巡检脚本')
    return
  }
  try {
    const res = await api.post('/api/inspect/runs', {
      device_ids: selectedDevices.value.map(d => d.id),
      item_ids: selectedItems.value.map(i => i.id),
      concurrency: concurrency.value,
    })
    currentRunId.value = res.run_id
    runState.value = 'running'
    detail.value = null
    ElMessage.success('巡检作业已开始，正在采集…')
    startRunPolling()
    loadRuns()
  } catch { /* 错误由 api 层提示 */ }
}

function startRunPolling() {
  stopRunPolling()
  runTimer = window.setInterval(async () => {
    if (!currentRunId.value) return
    try {
      const d = await api.get(`/api/inspect/runs/${currentRunId.value}`)
      detail.value = d
      if (d.status !== 'pending' && d.status !== 'running') {
        runState.value = 'done'
        stopRunPolling()
        ElMessage.success('巡检完成，已跳到巡检结果')
        loadRuns()
        // 跑完直接进第四步「查看与导出」，底部就是「完成，返回巡检记录」
        step.value = 3
      }
    } catch { /* 轮询失败不影响页面 */ }
  }, 3000)
}
function stopRunPolling() { if (runTimer) { window.clearInterval(runTimer); runTimer = undefined } }

async function viewHistory(row: any) {
  if (!row) return
  stopRunPolling()
  currentRunId.value = row.id
  runState.value = row.status === 'pending' || row.status === 'running' ? 'running' : 'done'
  detail.value = await api.get(`/api/inspect/runs/${row.id}`)
  view.value = 'wizard'
  step.value = 3
  if (runState.value === 'running') startRunPolling()
  window.scrollTo({ top: 0, behavior: 'smooth' })
}

function resetWizard() {
  stopRunPolling()
  view.value = 'wizard'
  step.value = 0
  detail.value = null
  currentRunId.value = null
  runState.value = 'idle'
  selectedDevices.value = []
  selectedItems.value = []
  deviceTableRef.value?.clearSelection()
  itemTableRef.value?.clearSelection()
}

async function exportData() {
  if (!currentRunId.value) { ElMessage.warning('请先选择巡检批次'); return }
  try {
    await api.download(`/api/inspect/runs/${currentRunId.value}/export`)
    ElMessage.success('巡检数据已导出')
  } catch { /* 错误由 api 层提示 */ }
}

// 直接导出历史批次的 Excel（不必先切到该批次）
async function exportRun(row: any) {
  try {
    await api.download(`/api/inspect/runs/${row.id}/export`)
    ElMessage.success(`批次 #${row.id} 已导出`)
  } catch { /* 错误由 api 层提示 */ }
}

// 导出 ZIP：每台设备一个纯文本（含实测值、判定说明、原始回显），便于逐台归档/派单
async function exportZip(runId: number | null) {
  if (!runId) { ElMessage.warning('请先选择巡检批次'); return }
  try {
    await api.download(`/api/inspect/runs/${runId}/export-zip`)
    ElMessage.success(`批次 #${runId} 的文本包已开始下载`)
  } catch { /* 错误由 api 层提示 */ }
}

// 删除一批巡检记录：连同逐项结果、报告文件、底层作业轨迹一起清
async function removeRun(row: any) {
  try {
    await ElMessageBox.confirm(
      `确认删除巡检批次 #${row.id}？该批的逐项巡检结果、报告文件与会话记录都会一并清除，不可恢复。`,
      '删除巡检记录', { type: 'warning', confirmButtonText: '确认删除', confirmButtonClass: 'el-button--danger' },
    )
  } catch { return }   // 点了取消
  try {
    await api.delete(`/api/inspect/runs/${row.id}`)
    ElMessage.success(`批次 #${row.id} 已删除`)
    if (detail.value?.id === row.id) { detail.value = null; view.value = 'list' }
    // 删掉的正好是当前页最后一条时回退一页，避免停在空页
    if (runs.value.length === 1 && page.value > 1) page.value--
    loadRuns()
  } catch { /* 错误由 api 层提示（运行中会拒绝删除） */ }
}

function viewRaw(row: any) {
  rawRow.value = row
  rawVisible.value = true}

async function openReport() {
  if (!currentRunId.value) return
  await api.post(`/api/inspect/runs/${currentRunId.value}/report`)
  window.open(`/api/inspect/runs/${currentRunId.value}/report?token=${encodeURIComponent(getToken())}`, '_blank')
}

onMounted(async () => {
  loadRuns()
  const [itemList, tplList, assetList] = await Promise.all([
    api.get('/api/inspect/items'),
    api.get('/api/inspect/templates'),
    api.get('/api/assets?size=200'),
  ])
  items.value = itemList
  tpls.value = tplList
  devices.value = assetList.items || []
  listTimer = window.setInterval(loadRuns, 8000)
})
onUnmounted(() => {
  stopRunPolling()
  if (listTimer) window.clearInterval(listTimer)
})
</script>

<style scoped>
.wizard-card { padding: 16px 20px 20px; }
.wizard-steps { padding: 8px 0 20px; }
.wizard-body { min-height: 430px; padding: 4px 0 8px; }
.step-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; margin-bottom: 12px; }
.step-title { font-size: 15px; font-weight: 600; color: var(--text-main, #1f2733); }
.step-tip { font-size: 12px; color: var(--text-sub, #6b7280); margin-top: 4px; }
.step-counter { font-size: 13px; color: var(--text-sub, #6b7280); white-space: nowrap; }
.step-counter b { color: var(--primary, #2f6fed); font-size: 16px; }
.step-actions { display: flex; gap: 8px; }
.filter-bar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 12px; }
.table-note { font-size: 12px; color: var(--text-sub, #6b7280); margin-top: 8px; }
.confirm-box { border: 1px solid var(--border, #e5e8ef); border-radius: 6px; padding: 12px 14px; min-height: 150px; }
.confirm-title { font-size: 13px; font-weight: 600; margin-bottom: 10px; }
.chip-list { display: flex; flex-wrap: wrap; gap: 6px; max-height: 110px; overflow: auto; }
.run-control { display: flex; align-items: center; gap: 16px; margin-top: 16px; padding-top: 14px; border-top: 1px dashed var(--border, #e5e8ef); }
.run-control-item { display: flex; align-items: center; gap: 8px; }
.run-label { font-size: 13px; color: var(--text-sub, #6b7280); }
.progress-box { margin-top: 16px; }
.progress-line { display: flex; justify-content: space-between; font-size: 12px; color: var(--text-sub, #6b7280); margin-bottom: 6px; }
.result-meta { font-size: 12px; color: var(--text-sub, #6b7280); margin: 4px 0 10px; }
.empty-block { display: flex; align-items: center; justify-content: center; height: 300px; color: var(--text-sub, #9ca3af); font-size: 13px; }
.wizard-actions { display: flex; justify-content: flex-end; gap: 8px; border-top: 1px solid var(--border, #e5e8ef); padding-top: 14px; margin-top: 8px; }
.head-actions { display: flex; align-items: center; gap: 10px; }
.list-card { padding: 16px 18px 14px; }
.list-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 12px; }
.list-sub { font-size: 12px; color: var(--text-sub, #6b7280); margin-top: 4px; }
.list-table :deep(.el-table__row) { cursor: pointer; }
.list-pager { margin-top: 10px; justify-content: flex-end; }
</style>
