<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">备份中心</div>
        <div class="page-subtitle">
          {{ view === 'list' ? '历史备份记录与快照下载 · 点「开始备份」再选设备执行' : '选择设备 → 选择备份内容 → 开始备份 → 查看与导出' }}
        </div>
      </div>
      <div class="head-actions">
        <el-button v-if="view === 'list'" type="primary" :icon="Plus" @click="startNew">开始备份</el-button>
        <el-button v-else @click="backToList">返回备份记录</el-button>
      </div>
    </div>

    <!-- 备份向导：点「开始备份」后才出现，默认不显示设备选择 -->
    <div v-if="view === 'wizard'" class="page-card wizard-card">
      <WizardSteps :steps="wizardSteps" :active="step" @jump="s => step = s" />

      <div class="wizard-body">
        <!-- 第一步：选择设备 -->
        <div v-show="step === 0">
          <div class="step-head">
            <div>
              <div class="step-title">第一步 · 选择要备份的设备</div>
              <div class="step-tip">勾选本次要备份的设备；未绑定 SSH 凭证的设备会记为失败</div>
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
            <el-table-column label="纳管" width="90">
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
          <div class="table-note">共 {{ filteredDevices.length }} 台设备，已选 {{ selectedDevices.length }} 台。</div>
        </div>

        <!-- 第二步：选择备份内容 -->
        <div v-show="step === 1">
          <div class="step-head">
            <div>
              <div class="step-title">第二步 · 选择要备份的内容</div>
              <div class="step-tip">每个内容项对应一组采集命令，可在下方展开查看；只采集你选中的内容</div>
            </div>
            <div class="step-counter">已选 <b>{{ selectedItems.length }}</b> 项 · 共 <b>{{ totalCommands }}</b> 条命令</div>
          </div>
          <div class="filter-bar">
            <el-button size="small" @click="selectAllItems">全选内容</el-button>
            <el-button size="small" @click="selectDefaultItems">恢复默认</el-button>
            <el-button link type="primary" @click="selectedKeys = []">清空选择</el-button>
          </div>
          <div class="item-grid">
            <div v-for="item in items" :key="item.key"
                 :class="['item-card', { active: selectedKeys.includes(item.key) }]"
                 @click="toggleItem(item.key)">
              <div class="item-head">
                <el-checkbox :model-value="selectedKeys.includes(item.key)" @click.stop @change="() => toggleItem(item.key)" />
                <span class="item-name">{{ item.name }}</span>
                <el-tag v-if="item.default" size="small" type="info" effect="plain">默认</el-tag>
              </div>
              <div class="item-desc">{{ item.description }}</div>
              <div class="item-cmds">
                <code v-for="(cmd, i) in item.cmds" :key="i">{{ cmd }}</code>
              </div>
            </div>
          </div>
          <div v-if="!selectedKeys.length" class="state-abnormal" style="margin-top:10px;font-size:12px">
            请至少选择一项备份内容
          </div>
        </div>

        <!-- 第三步：开始备份 -->
        <div v-show="step === 2">
          <div class="step-head">
            <div>
              <div class="step-title">第三步 · 确认并开始备份</div>
              <div class="step-tip">核对设备与内容清单，设置并发数后提交；提交后可实时查看进度</div>
            </div>
          </div>
          <el-row :gutter="12">
            <el-col :span="12">
              <div class="section-title">备份设备（{{ selectedDevices.length }} 台）</div>
              <div class="confirm-list">
                <div v-for="d in selectedDevices" :key="d.id" class="confirm-row">
                  <span>{{ d.name }}</span><span class="muted">{{ d.mgmt_ip }}</span>
                </div>
              </div>
            </el-col>
            <el-col :span="12">
              <div class="section-title">备份内容（{{ selectedItems.length }} 项）</div>
              <div class="confirm-list">
                <div v-for="i in selectedItems" :key="i.key" class="confirm-row">
                  <span>{{ i.name }}</span>
                  <span class="muted">{{ i.cmds.join(' · ') }}</span>
                </div>
              </div>
            </el-col>
          </el-row>
          <div class="filter-bar" style="margin-top:14px">
            <span class="muted">并发数</span>
            <el-input-number v-model="concurrency" :min="1" :max="30" size="small" />
            <el-button type="primary" :disabled="submitting" @click="submitBackup">
              {{ submitting ? '提交中…' : '开始备份' }}
            </el-button>
          </div>

          <div v-if="jobId" class="progress-panel">
            <div class="section-title">
              备份进度
              <span class="muted">批次 #{{ jobId }} · {{ jobDetail?.status || '执行中' }}</span>
            </div>
            <el-progress :percentage="jobDetail?.progress || 0" :status="progressStatus" />
            <div class="table-note">
              成功 {{ jobDetail?.success_count || 0 }} 台 · 失败 {{ jobDetail?.fail_count || 0 }} 台 · 共 {{ jobDetail?.device_count || selectedDevices.length }} 台
            </div>
            <el-table :data="jobDetail?.devices || []" size="small" max-height="240" style="margin-top:8px">
              <el-table-column prop="device_name" label="设备名称" min-width="140" />
              <el-table-column prop="mgmt_ip" label="管理IP" width="130" />
              <el-table-column label="状态" width="100">
                <template #default="{ row }"><StatusTag :status="row.status" /></template>
              </el-table-column>
              <el-table-column label="说明" min-width="220">
                <template #default="{ row }">
                  <span v-if="row.error" class="state-abnormal">{{ row.error }}</span>
                  <span v-else class="muted">
                    已生成 {{ row.snapshots.length }} 份快照：{{ row.snapshots.map((s:any)=>s.items.join('/')).join('；') || '—' }}
                  </span>
                </template>
              </el-table-column>
            </el-table>
          </div>
        </div>

        <!-- 第四步：查看与导出 -->
        <div v-show="step === 3">
          <div class="step-head">
            <div>
              <div class="step-title">第四步 · 查看备份数据与导出</div>
              <div class="step-tip">平台内查看配置全文、对比快照，或导出文件下载到本地</div>
            </div>
            <div class="step-counter">
              <el-button size="small" @click="doExport">导出 Excel</el-button>
              <el-button size="small" :icon="Download" @click="downloadJobZip(jobId)">打包下载 ZIP</el-button>
            </div>
          </div>
          <div class="kpi-row" style="grid-template-columns:repeat(4,1fr)">
            <div class="kpi-card"><div class="kpi-num">{{ snapshots.length }}</div><div class="kpi-label">当前快照</div></div>
            <div class="kpi-card"><div class="kpi-num">{{ jobDetail?.success_count ?? 0 }}</div><div class="kpi-label">备份成功</div></div>
            <div class="kpi-card"><div class="kpi-num fail">{{ jobDetail?.fail_count ?? 0 }}</div><div class="kpi-label">备份失败</div></div>
            <div class="kpi-card"><div class="kpi-num">{{ selectedItems.length }}</div><div class="kpi-label">备份内容项</div></div>
          </div>
          <el-table :data="snapshots" size="small" max-height="380" highlight-current-row>
            <el-table-column prop="id" label="#" width="55" />
            <el-table-column prop="device_name" label="设备名称" width="140" />
            <el-table-column prop="mgmt_ip" label="管理IP" width="130" />
            <el-table-column prop="reason_label" label="类型" width="100" />
            <el-table-column label="内容项" min-width="200">
              <template #default="{ row }">{{ row.content_items.join('、') || '—' }}</template>
            </el-table-column>
            <el-table-column label="大小" width="90">
              <template #default="{ row }">{{ formatSize(row.size) }}</template>
            </el-table-column>
            <el-table-column label="采集时间" width="150">
              <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
            </el-table-column>
            <el-table-column label="操作" width="220" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" size="small" @click="viewSnap(row)">查看</el-button>
                <el-button link type="primary" size="small" @click="downloadSnap(row)">下载</el-button>
                <el-button link type="primary" size="small" @click="openCompare(row)">对比</el-button>
              </template>
            </el-table-column>
          </el-table>
        </div>

        <div class="wizard-footer">
          <el-button v-if="step > 0 && step < 3" @click="step--">上一步</el-button>
          <el-button v-if="step === 0" type="primary" :disabled="!selectedDevices.length" @click="step = 1">
            下一步：选择备份内容
          </el-button>
          <el-button v-if="step === 1" type="primary" :disabled="!selectedKeys.length" @click="step = 2">
            下一步：开始备份
          </el-button>
          <!-- 第三步跑完（正常会自动进第四步，这里兜底）：直接给「完成」回备份记录 -->
          <template v-if="step === 2 && jobFinished">
            <el-button type="primary" @click="step = 3">查看备份结果</el-button>
            <el-button :icon="CircleCheck" @click="finishWizard">完成，返回备份记录</el-button>
          </template>
          <!-- 最后一步是终点：不叫「上一步」，点「完成」直接回备份记录列表 -->
          <el-button v-if="step === 3" @click="resetWizard">再备份一次</el-button>
          <el-button v-if="step === 3" type="primary" :icon="CircleCheck" @click="finishWizard">
            完成，返回备份记录
          </el-button>
        </div>
      </div>
    </div>

    <div v-else class="page-card list-card">
      <!-- 默认视图：只有备份记录与快照，可查看/下载；不显示任何设备 -->
      <div class="list-head">
        <div>
          <div class="section-title" style="margin:0">备份记录</div>
          <div class="list-sub">共 {{ jobTotal }} 批 · 点批次查看结果，「下载 ZIP」整批取走每台设备的配置文件</div>
        </div>
        <div class="head-actions">
          <el-button size="small" :icon="Refresh" @click="reloadList">刷新</el-button>
          <el-button size="small" type="primary" :icon="Download" @click="doExport">导出汇总 (Excel)</el-button>
        </div>
      </div>
      <el-tabs v-model="recordsTab">
        <el-tab-pane label="批次记录" name="jobs">
          <el-table :data="jobs" size="small" class="list-table" highlight-current-row max-height="540"
                    @row-click="openHistory">
            <el-table-column prop="id" label="#" width="65" />
            <el-table-column label="状态" width="105">
              <template #default="{ row }"><StatusTag :status="row.status" /></template>
            </el-table-column>
            <el-table-column prop="operator" label="操作人" width="110" />
            <el-table-column label="备份内容" min-width="200">
              <template #default="{ row }">{{ (row.items || []).join('、') || '运行配置' }}</template>
            </el-table-column>
            <el-table-column prop="device_count" label="设备数" width="85" />
            <el-table-column prop="success_count" label="成功" width="75" />
            <el-table-column prop="fail_count" label="失败" width="75" />
            <el-table-column label="时间" width="170">
              <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
            </el-table-column>
            <el-table-column label="操作" width="200" fixed="right">
              <template #default="{ row }">
                <el-button link type="success" size="small" @click.stop="downloadJobZip(row.id)">下载 ZIP</el-button>
                <el-button link type="danger" size="small" :icon="Delete" @click.stop="removeJob(row)">删除</el-button>
              </template>
            </el-table-column>
            <template #empty>
              <el-empty description="还没有备份批次，点右上角「开始备份」执行第一批" :image-size="80" />
            </template>
          </el-table>
          <el-pagination v-model:current-page="jobPage" :page-size="20" :total="jobTotal" class="list-pager"
                         layout="total, prev, pager, next" @change="loadJobs" />
        </el-tab-pane>
        <el-tab-pane label="全部快照" name="snaps">
          <div class="list-sub" style="margin-bottom:8px">所有设备的配置快照 · 可在线查看全文或下载到本地</div>
          <el-table :data="allSnaps" size="small" v-loading="allLoading" max-height="540">
            <el-table-column prop="id" label="#" width="55" />
            <el-table-column prop="device_name" label="设备名称" width="130" show-overflow-tooltip />
            <el-table-column prop="mgmt_ip" label="管理IP" width="125" />
            <el-table-column prop="reason_label" label="类型" width="95" />
            <el-table-column label="内容项" min-width="180">
              <template #default="{ row }">{{ row.content_items.join('、') || '—' }}</template>
            </el-table-column>
            <el-table-column label="大小" width="85">
              <template #default="{ row }">{{ formatSize(row.size) }}</template>
            </el-table-column>
            <el-table-column label="批次" width="70">
              <template #default="{ row }">#{{ row.job_id || '—' }}</template>
            </el-table-column>
            <el-table-column label="采集时间" width="170">
              <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
            </el-table-column>
            <el-table-column label="操作" width="180" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" size="small" @click="viewSnap(row)">查看</el-button>
                <el-button link type="success" size="small" @click="downloadSnap(row)">下载</el-button>
                <el-button link type="primary" size="small" @click="openCompare(row)">对比</el-button>
              </template>
            </el-table-column>
            <template #empty>
              <el-empty description="还没有备份快照。完成一次备份后，这里会保留全部历史配置，可随时查看和下载" :image-size="80" />
            </template>
          </el-table>
          <el-pagination v-model:current-page="allSnapPage" :page-size="20" :total="allSnapTotal" class="list-pager"
                         layout="total, prev, pager, next" @change="loadAllSnapshots" />
        </el-tab-pane>
      </el-tabs>
    </div>

    <!-- 快照全文抽屉 -->
    <el-drawer v-model="snapDrawer" :title="`配置快照 · ${snapDetail?.device_name || ''}`" size="720px">
      <div v-if="snapDetail">
        <div class="snap-meta">
          <el-tag size="small" effect="plain">快照 #{{ snapDetail.id }}</el-tag>
          <el-tag size="small" type="info" effect="plain">{{ snapDetail.reason_label }}</el-tag>
          <span class="muted">{{ snapDetail.mgmt_ip }}</span>
          <span class="muted">{{ formatTime(snapDetail.created_at) }}</span>
          <span style="flex:1"></span>
          <el-button size="small" type="primary" :icon="Download" @click="downloadSnap(snapDetail)">下载配置</el-button>
        </div>
        <div class="section-title">内容项：{{ snapDetail.items.join('、') || '—' }}</div>
        <div class="section-title">配置全文</div>
        <div class="code-block" style="max-height:70vh">{{ snapDetail.content }}</div>
      </div>
    </el-drawer>

    <!-- 快照对比 -->
    <el-dialog v-model="compareVisible" title="快照对比" width="900px" append-to-body>
      <div class="select-hint">将「{{ compareBase?.device_name }}」的当前快照与另一份快照做文本差异对比</div>
      <el-select v-model="compareWith" placeholder="选择要对比的快照" style="width:100%;margin:8px 0">
        <el-option v-for="s in compareCandidates" :key="s.id"
                   :label="`#${s.id} · ${s.reason_label} · ${formatTime(s.created_at)}`" :value="s.id" />
      </el-select>
      <div v-if="compareResult" class="code-block" style="max-height:55vh">{{ compareResult || '（无差异）' }}</div>
      <template #footer>
        <el-button @click="compareVisible = false">关闭</el-button>
        <el-button type="primary" :disabled="!compareWith" @click="doCompare">开始对比</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Refresh, Download, Plus, Delete, CircleCheck } from '@element-plus/icons-vue'
import { api } from '../api'
import StatusTag from '../components/StatusTag.vue'
import WizardSteps from '../components/WizardSteps.vue'

const router = useRouter()
// list = 只看历史记录（默认）；wizard = 选设备执行备份（点「开始备份」才进）
const view = ref<'list' | 'wizard'>('list')
const step = ref(0)
const devices = ref<any[]>([]); const deviceTableRef = ref<any>(null)
const deviceKeyword = ref(''); const deviceRole = ref(''); const deviceVendor = ref('')
const onlyManaged = ref(false); const selectedDevices = ref<any[]>([])
const items = ref<any[]>([]); const selectedKeys = ref<string[]>([])

const concurrency = ref(10); const submitting = ref(false)
const jobId = ref<number | null>(null); const jobDetail = ref<any>(null)
let pollTimer: number | null = null

const snapshots = ref<any[]>([])
const jobs = ref<any[]>([]); const jobPage = ref(1); const jobTotal = ref(0)
const allSnaps = ref<any[]>([]); const allSnapPage = ref(1); const allSnapTotal = ref(0)
const allLoading = ref(false)
const recordsTab = ref<'jobs' | 'snaps'>('jobs')
const snapDrawer = ref(false); const snapDetail = ref<any>(null)
const compareVisible = ref(false); const compareBase = ref<any>(null)
const compareCandidates = ref<any[]>([]); const compareWith = ref<number | null>(null)
const compareResult = ref('')

const roles = computed(() => Array.from(new Set(devices.value.map((d: any) => d.role).filter(Boolean))))
const vendors = computed(() => Array.from(new Set(devices.value.map((d: any) => d.vendor).filter(Boolean))))
const filteredDevices = computed(() => devices.value.filter((d: any) => {
  const k = deviceKeyword.value.trim().toLowerCase()
  if (k && !d.name.toLowerCase().includes(k) && !d.mgmt_ip.includes(k)) return false
  if (deviceRole.value && d.role !== deviceRole.value) return false
  if (deviceVendor.value && d.vendor !== deviceVendor.value) return false
  if (onlyManaged.value && !(d.credential_id || d.managed)) return false
  return true
}))
const selectedItems = computed(() => items.value.filter((i: any) => selectedKeys.value.includes(i.key)))
const totalCommands = computed(() => selectedItems.value.reduce((n: number, i: any) => n + i.cmds.length, 0))
const jobStateText = computed(() => {
  if (!jobId.value) return '待提交'
  if (pollTimer) return `执行中 ${jobDetail.value?.progress || 0}%`
  return jobDetail.value?.status === 'success' ? '备份完成' : (jobDetail.value?.status || '已完成')
})
// 本批是否已经跑完（含失败/部分成功）：决定第三步底部是否给「查看结果 / 完成」
const jobFinished = computed(() => !!jobDetail.value && !['pending', 'running'].includes(jobDetail.value.status))
const progressStatus = computed(() => {
  const s = jobDetail.value?.status
  if (s === 'success') return 'success'
  if (s === 'failed' || s === 'partial') return 'exception'
  return ''
})
// 向导步骤：宽度由内容决定，不拉满整行
const wizardSteps = computed(() => [
  { title: '选择设备', description: `已选 ${selectedDevices.value.length} 台` },
  { title: '选择备份内容', description: `已选 ${selectedItems.value.length} 项` },
  { title: '开始备份', description: jobStateText.value },
  { title: '查看与导出', description: '在线查看 / 下载文件' },
])

function formatTime(t: string) { return t ? t.replace('T', ' ').slice(0, 19) : '—' }
function formatSize(n: number) { return n > 1024 ? `${(n / 1024).toFixed(1)} KB` : `${n} B` }
function goAssets() { router.push({ name: 'assets' }) }
function toggleItem(key: string) {
  const i = selectedKeys.value.indexOf(key)
  if (i >= 0) selectedKeys.value.splice(i, 1)
  else selectedKeys.value.push(key)
}
function selectAllItems() { selectedKeys.value = items.value.map((i: any) => i.key) }
function selectDefaultItems() { selectedKeys.value = items.value.filter((i: any) => i.default).map((i: any) => i.key) }

async function loadDevices() {
  devices.value = (await api.get('/api/assets?size=200')).items
}
async function loadItems() {
  items.value = await api.get('/api/backup/items')
  selectDefaultItems()
}
async function loadJobs() {
  const res = await api.get(`/api/backup/jobs?page=${jobPage.value}&size=20`)
  jobs.value = res.items; jobTotal.value = res.total
}

/** 点「开始备份」才进入向导：默认页面只有历史记录，不显示设备。 */
function startNew() {
  resetWizard()
}

/** 退出向导，回到备份记录列表。 */
function backToList() {
  stopPoll()
  view.value = 'list'
  loadJobs()
  loadAllSnapshots()
}

/** 第四步点「完成」：回备份记录列表，刚跑完的这批就在最上面。 */
function finishWizard() {
  backToList()
  ElMessage.success('已返回备份记录，本批在最上方')
}

/** 列表刷新（批次 + 快照）。 */
function reloadList() {
  loadJobs()
  loadAllSnapshots()
}
async function loadSnapshots(job: number | null = null) {
  const url = job ? `/api/backup/snapshots?job_id=${job}&size=200` : '/api/backup/snapshots?size=200'
  snapshots.value = (await api.get(url)).items
}
async function loadAllSnapshots() {
  allLoading.value = true
  try {
    const res = await api.get(`/api/backup/snapshots?page=${allSnapPage.value}&size=20`)
    allSnaps.value = res.items
    allSnapTotal.value = res.total
  } finally { allLoading.value = false }
}

async function submitBackup() {
  if (!selectedDevices.value.length) { ElMessage.warning('请先选择设备'); return }
  if (!selectedKeys.value.length) { ElMessage.warning('请至少选择一项备份内容'); return }
  submitting.value = true
  try {
    const res = await api.post('/api/backup/backup', {
      device_ids: selectedDevices.value.map((d: any) => d.id),
      item_ids: [...selectedKeys.value],
      concurrency: concurrency.value,
    })
    jobId.value = res.job_id
    ElMessage.success('备份作业已提交')
    await refreshJob()
    startPoll()
  } finally { submitting.value = false }
}
function startPoll() {
  stopPoll()
  pollTimer = window.setInterval(async () => {
    await refreshJob()
    if (jobDetail.value && !['pending', 'running'].includes(jobDetail.value.status)) {
      stopPoll()
      await loadSnapshots(jobId.value)
      await loadJobs()
      await loadAllSnapshots()
      ElMessage.success('备份完成，已跳到备份结果')
      // 跑完直接进第四步「查看与导出」，底部就是「完成，返回备份记录」
      step.value = 3
    }
  }, 1200)
}
function stopPoll() { if (pollTimer) { window.clearInterval(pollTimer); pollTimer = null } }
async function refreshJob() {
  if (!jobId.value) return
  jobDetail.value = await api.get(`/api/backup/jobs/${jobId.value}`)
}

function resetWizard() {
  stopPoll()
  view.value = 'wizard'
  step.value = 0; jobId.value = null; jobDetail.value = null
  selectedDevices.value = []; deviceTableRef.value?.clearSelection()
  selectDefaultItems(); snapshots.value = []
}

async function openHistory(row: any) {
  if (!row) return
  jobId.value = row.id
  await refreshJob()
  await loadSnapshots(row.id)
  view.value = 'wizard'
  step.value = 3
  window.scrollTo({ top: 0, behavior: 'smooth' })
}

async function viewSnap(row: any) {
  snapDetail.value = await api.get(`/api/backup/snapshots/${row.id}`)
  snapDrawer.value = true
}
async function downloadSnap(row: any) {
  try { await api.download(`/api/backup/snapshots/${row.id}/export`); ElMessage.success('下载已开始') }
  catch (e: any) { ElMessage.error(e.message) }
}
// 整批备份打包下载：每台设备每份配置一个 .txt，文件名带采集时间
async function downloadJobZip(jobIdOrRow: any) {
  const id = typeof jobIdOrRow === 'object' && jobIdOrRow ? jobIdOrRow.id : jobIdOrRow
  if (!id) { ElMessage.warning('请先选择备份批次'); return }
  try {
    await api.download(`/api/backup/jobs/${id}/export-zip`)
    ElMessage.success(`批次 #${id} 的配置文本包已开始下载`)
  } catch (e: any) { ElMessage.error(e.message) }
}

// 删除一批备份记录：连同该批快照、变更集、逐台结果一起清
async function removeJob(row: any) {
  try {
    await ElMessageBox.confirm(
      `确认删除备份批次 #${row.id}？该批采集的配置快照、变更集与会话记录都会一并清除，不可恢复。`,
      '删除备份记录', { type: 'warning', confirmButtonText: '确认删除', confirmButtonClass: 'el-button--danger' },
    )
  } catch { return }   // 点了取消
  try {
    await api.delete(`/api/backup/jobs/${row.id}`)
    ElMessage.success(`批次 #${row.id} 已删除`)
    if (jobId.value === row.id) { jobId.value = null; snapshots.value = []; view.value = 'list' }
    if (jobs.value.length === 1 && jobPage.value > 1) jobPage.value--
    reloadList()
  } catch { /* 错误由 api 层提示（运行中会拒绝删除） */ }
}
async function doExport() {
  try {
    const url = jobId.value ? `/api/backup/export?job_id=${jobId.value}` : '/api/backup/export'
    await api.download(url); ElMessage.success('导出已开始')
  } catch (e: any) { ElMessage.error(e.message) }
}
async function openCompare(row: any) {
  compareBase.value = row
  compareWith.value = null; compareResult.value = ''
  compareCandidates.value = snapshots.value.filter((s: any) => s.device_id === row.device_id && s.id !== row.id)
  compareVisible.value = true
}
async function doCompare() {
  if (!compareBase.value || !compareWith.value) return
  const d = await api.get(`/api/backup/snapshots/${compareBase.value.id}/compare?with_id=${compareWith.value}`)
  compareResult.value = d.diff
}

onMounted(async () => {
  await Promise.all([loadDevices(), loadItems(), loadJobs(), loadSnapshots(), loadAllSnapshots()])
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
.filter-bar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 12px; }
.table-note { font-size: 12px; color: var(--text-sub, #6b7280); margin-top: 8px; }
.empty-block { display: flex; align-items: center; justify-content: center; height: 220px; color: var(--text-sub, #9ca3af); font-size: 13px; }
.item-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; }
.item-card {
  border: 1px solid var(--el-border-color); border-radius: 8px; padding: 12px;
  cursor: pointer; transition: all .15s; background: var(--el-bg-color);
}
.item-card:hover { border-color: var(--primary); }
.item-card.active { border-color: var(--primary); box-shadow: 0 0 0 1px var(--primary) inset; }
.item-head { display: flex; align-items: center; gap: 8px; }
.item-name { font-weight: 600; font-size: 14px; }
.item-desc { font-size: 12px; color: var(--el-text-color-secondary); margin: 8px 0; min-height: 34px; }
.item-cmds { display: flex; flex-direction: column; gap: 3px; }
.item-cmds code {
  font-family: Consolas, Monaco, monospace; font-size: 11px;
  background: var(--el-fill-color-light); padding: 2px 6px; border-radius: 3px;
}
.confirm-list {
  border: 1px solid var(--el-border-color-light); border-radius: 6px;
  max-height: 180px; overflow: auto; padding: 6px 10px;
}
.confirm-row { display: flex; justify-content: space-between; gap: 10px; padding: 4px 0; font-size: 12px; }
.confirm-row .muted { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.progress-panel { margin-top: 16px; border-top: 1px dashed var(--el-border-color); padding-top: 12px; }
.snap-meta { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 10px; }
.kpi-row { margin-bottom: 12px; }
.kpi-card { border: 1px solid var(--border, #e5e8ef); border-radius: 8px; padding: 14px 16px; text-align: center; }
.kpi-num { font-size: 26px; font-weight: 600; color: var(--primary, #2f6fed); line-height: 1.2; }
.kpi-num.fail { color: var(--el-color-danger, #e34d59); }
.kpi-label { font-size: 12px; color: var(--text-sub, #6b7280); margin-top: 4px; }
.head-actions { display: flex; align-items: center; gap: 10px; }
.list-card { padding: 16px 18px 14px; }
.list-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 10px; }
.list-sub { font-size: 12px; color: var(--text-sub, #6b7280); margin-top: 4px; }
.list-table :deep(.el-table__row) { cursor: pointer; }
.list-pager { margin-top: 10px; justify-content: flex-end; }
</style>
