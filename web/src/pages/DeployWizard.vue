<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">下发向导</div>
        <div class="page-subtitle">选模板 → 选目标 → 配变量 → 预演确认 → 执行</div>
      </div>
      <el-button @click="$router.push('/deploy')">返回配置下发</el-button>
    </div>

    <div class="page-card" style="padding:20px">
      <el-steps :active="step" finish-status="success" align-center class="wizard-steps">
        <el-step title="选模板" />
        <el-step title="选目标" />
        <el-step title="配变量" />
        <el-step title="预演确认" />
        <el-step title="执行" />
      </el-steps>

      <div class="wizard-body">
        <!-- Step 1: 选模板 -->
        <div v-if="step === 0">
          <div class="section-title">选择配置模板</div>
          <div class="toolbar" style="margin-bottom:10px">
            <el-input v-model="tplKeyword" placeholder="搜索模板名称 / 说明 / 厂商" clearable style="width:280px" />
            <el-select v-model="tplCategory" placeholder="全部分组" clearable style="width:180px">
              <el-option v-for="c in categories" :key="c.key" :label="c.name" :value="c.key" />
            </el-select>
            <span style="flex:1"></span>
            <el-tag type="primary">找到 {{ filteredTemplates.length }} 个模板</el-tag>
          </div>
          <el-table ref="tplTableRef" :data="filteredTemplates" size="small" highlight-current-row
                    @current-change="onTemplateSelect">
            <el-table-column prop="name" label="模板名称" min-width="200" />
            <el-table-column label="分组" width="110">
              <template #default="{ row }">{{ categoryName(row.category) }}</template>
            </el-table-column>
            <el-table-column prop="vendor" label="厂商" width="90">
              <template #default="{ row }">{{ vendorName(row.vendor) }}</template>
            </el-table-column>
            <el-table-column prop="role" label="角色" width="90" />
            <el-table-column prop="version" label="版本" width="80">
              <template #default="{ row }">v{{ row.version }}</template>
            </el-table-column>
            <el-table-column prop="description" label="说明" min-width="180" />
            <el-table-column label="操作" width="100">
              <template #default="{ row }">
                <el-button link type="primary" size="small" @click="openPreview(row)">全文查看</el-button>
              </template>
            </el-table-column>
          </el-table>
          <div v-if="selectedTemplate" class="select-hint" style="margin-top:10px">
            已选模板：<b>{{ selectedTemplate.name }}</b>（v{{ selectedTemplate.version }}）·
            <el-button link type="primary" size="small" @click="openPreview(selectedTemplate)">全屏查看命令全文</el-button>
          </div>
          <div v-else class="select-hint" style="margin-top:10px">点击模板行即可全屏查看完整命令，确认无误后再进行下一步。</div>
        </div>

        <!-- Step 2: 选目标 -->
        <div v-if="step === 1">
          <div class="section-title">选择目标设备</div>
          <div class="select-hint">按分组选择或逐台勾选；超过 {{ dangerThreshold }} 台需二次确认</div>
          <div class="toolbar" style="margin-bottom:10px">
            <el-select v-model="selectedGroups" multiple placeholder="按分组选择" style="width:320px" @change="applyGroups">
              <el-option v-for="g in groups" :key="g.id" :label="g.name" :value="g.id" />
            </el-select>
            <el-input v-model="deviceKeyword" placeholder="搜索设备" clearable style="width:200px" />
            <span style="flex:1"></span>
            <el-tag type="primary">已选 {{ selectedDevices.length }} 台</el-tag>
          </div>
          <el-table :data="filteredDevices" size="small" height="360" ref="deviceTable"
                    @selection-change="selectedDevices = $event">
            <el-table-column type="selection" width="45" />
            <el-table-column prop="name" label="设备名" width="140" />
            <el-table-column prop="mgmt_ip" label="管理 IP" width="120" />
            <el-table-column prop="vendor" label="厂商" width="80">
              <template #default="{ row }">{{ row.vendor === 'huawei' ? '华为' : 'H3C' }}</template>
            </el-table-column>
            <el-table-column prop="role" label="角色" width="80">
              <template #default="{ row }">{{ ({core:'核心',agg:'汇聚',access:'接入'} as any)[row.role] || row.role }}</template>
            </el-table-column>
            <el-table-column prop="biz_system" label="业务系统" width="130">
              <template #default="{ row }">{{ row.biz_system || '—' }}</template>
            </el-table-column>
            <el-table-column prop="online" label="状态" width="80">
              <template #default="{ row }"><StatusTag :status="row.online" /></template>
            </el-table-column>
          </el-table>
        </div>

        <!-- Step 3: 配变量 -->
        <div v-if="step === 2">
          <div class="section-title">配置变量</div>
          <div class="select-hint">变量按 全局 → 分组 → 设备 三层合并，设备级覆盖分组级</div>
          <el-form label-position="top" size="small">
            <el-form-item v-for="(spec, key) in selectedTemplate?.schema?.properties || {}" :key="key" :label="`${key} ${selectedTemplate?.schema?.required?.includes(key) ? '*' : ''}`">
              <el-input v-model="variables[key]" :placeholder="spec.description || String(key)" />
            </el-form-item>
          </el-form>
          <div class="section-title">执行参数</div>
          <el-row :gutter="12">
            <el-col :span="8"><el-form-item label="并发数（1-30）">
              <el-input-number v-model="concurrency" :min="1" :max="30" style="width:100%" />
            </el-form-item></el-col>
            <el-col :span="8"><el-form-item label="放量方式">
              <el-select v-model="mode" style="width:100%">
                <el-option label="灰度（1台→10%→全量）" value="gray" />
                <el-option label="全量一次下发" value="full" />
              </el-select>
            </el-form-item></el-col>
            <el-col :span="8"><el-form-item label="危险命令">
              <el-checkbox v-model="dangerEnabled">允许 save/reset 等</el-checkbox>
            </el-form-item></el-col>
          </el-row>
          <div v-if="dangerEnabled" style="color:var(--abnormal);font-size:12px">
            警告：启用危险命令后，预演会标注不可自动回滚的原生命令，请仔细核对。
          </div>
        </div>

        <!-- Step 4: 预演确认 -->
        <div v-if="step === 3">
          <div class="section-title">预演摘要（不落设备）</div>
          <div v-if="!dryResult">
            <el-alert type="info" :closable="false" title="点击『生成预演』按钮，将逐台渲染命令并生成配置 diff（不落设备）。">
            </el-alert>
            <el-button type="primary" style="margin-top:12px" @click="doDryRun">生成预演</el-button>
          </div>
          <template v-else>
            <div class="kpi-row" style="grid-template-columns:repeat(4,1fr)">
              <div class="kpi-card"><div class="k-label">影响设备</div><div class="k-value">{{ dryResult.summary.device_count }}</div></div>
              <div class="kpi-card"><div class="k-label">命令总数</div><div class="k-value">{{ dryResult.summary.command_count }}</div></div>
              <div class="kpi-card"><div class="k-label">危险命令</div>
                <div class="k-value" :class="dryResult.summary.danger_count ? 'state-abnormal' : 'state-normal'">{{ dryResult.summary.danger_count }}</div>
              </div>
              <div class="kpi-card"><div class="k-label">模板版本</div><div class="k-value" style="font-size:16px">v{{ dryResult.summary.template_version }}</div></div>
            </div>
            <div v-if="dryResult.summary.danger_commands?.length" class="code-block state-abnormal" style="margin-bottom:12px">
              危险命令：{{ dryResult.summary.danger_commands.join(' | ') }}
            </div>
            <div style="margin:10px 0">
              <el-button size="small" @click="openPreview(selectedTemplate)">查看模板全文（核对命令）</el-button>
            </div>
            <div class="section-title">逐台命令预览（前 20 台）· 点击命令框可放大全屏查看</div>
            <div v-for="it in dryResult.items" :key="it.device_id" style="margin-bottom:8px">
              <div style="display:flex;align-items:center;gap:8px;margin-bottom:4px">
                <span style="font-weight:600;font-size:12px">{{ it.device_name }}</span>
                <el-button link type="primary" size="small" :icon="ZoomIn" @click="openDryPreview(it)">放大查看</el-button>
              </div>
              <div class="code-block dry-cmd" style="max-height:120px" @click="openDryPreview(it)" title="点击放大到全屏查看">
                <div v-for="(c,i) in it.commands" :key="i">{{ c }}</div>
              </div>
            </div>
            <el-checkbox v-model="confirmed" style="margin-top:12px">
              我已核对变更范围与 diff，确认执行（本次作业将写入审计）
            </el-checkbox>
          </template>
        </div>

        <!-- Step 5: 执行 -->
        <div v-if="step === 4">
          <div class="exec-panel">
            <el-icon size="48" :color="execRunning ? '#2f6fed' : (execOk ? '#2E9E5B' : '#D64545')">
              <Loading v-if="execRunning" />
              <CircleCheckFilled v-else-if="execOk" />
              <CircleCloseFilled v-else />
            </el-icon>
            <div class="exec-title">
              {{ execRunning ? '正在下发…' : execOk ? '下发成功' : '下发失败' }}
            </div>
            <div class="exec-sub">
              下发任务 #{{ jobId }}
              <template v-if="execState">
                · 成功 <b>{{ execState.success_count }}</b> 台 · 失败 <b>{{ execState.fail_count }}</b> 台
                <span v-if="execState.abort_reason"> · {{ execState.abort_reason }}</span>
              </template>
              <template v-else> · 正在读取执行结果…</template>
            </div>
            <div v-if="execState && !execRunning" class="kpi-row" style="grid-template-columns:repeat(3,1fr);max-width:640px;margin:16px auto 0">
              <div class="kpi-card"><div class="k-label">设备总数</div><div class="k-value">{{ execState.device_count }}</div></div>
              <div class="kpi-card"><div class="k-label">成功</div><div class="k-value state-normal">{{ execState.success_count }}</div></div>
              <div class="kpi-card"><div class="k-label">失败</div><div class="k-value state-abnormal">{{ execState.fail_count }}</div></div>
            </div>
            <el-alert v-if="firstError" type="error" :closable="false" show-icon
                      title="下发失败原因" :description="firstError"
                      style="text-align:left;max-width:820px;margin:16px auto 0" />
            <div style="margin-top:20px;display:flex;gap:10px;justify-content:center">
              <el-button @click="$router.push('/deploy')">前往配置下发查看</el-button>
              <el-button v-if="executeEnabled && execState && !execRunning && !execOk" type="primary" @click="retryJob">
                重新预演一次
              </el-button>
            </div>
          </div>
        </div>
      </div>

      <div class="wizard-footer" v-if="step < 4">
        <el-button v-if="step > 0" @click="prevStep">上一步</el-button>
        <el-button v-if="step < 3" type="primary" @click="nextStep">下一步</el-button>
        <el-tooltip content="执行下发需要管理员角色" :disabled="isAdmin" placement="top">
          <span>
            <el-button v-if="step === 3" type="danger" :disabled="!dryResult || !confirmed || !isAdmin" @click="doExecute">
              确认并执行
            </el-button>
          </span>
        </el-tooltip>
        <span v-if="step === 3 && !isAdmin" class="muted" style="margin-left:8px">当前为{{ roleLabel }}，只能预演，执行需管理员</span>
      </div>
    </div>

    <!-- 模板全文全屏预览：选中模板即弹出，命令逐行展示，便于执行前核对 -->
    <el-dialog v-model="tplPreviewVisible" fullscreen
               :title="`模板全文预览 · ${previewTpl?.name || ''}`" class="tpl-fullscreen">
      <template v-if="previewTpl">
        <div class="tpl-meta">
          <el-tag type="primary" effect="plain">v{{ previewTpl.version }}</el-tag>
          <el-tag effect="plain">{{ categoryName(previewTpl.category) }}</el-tag>
          <el-tag effect="plain">{{ vendorName(previewTpl.vendor) }}</el-tag>
          <el-tag effect="plain">{{ previewTpl.role }}</el-tag>
          <span class="muted">{{ previewTpl.description }}</span>
        </div>
        <div class="section-title">命令正文（Jinja2）· {{ bodyLines.length }} 行</div>
        <div class="tpl-code">
          <div class="tpl-line" v-for="(line, i) in bodyLines" :key="i">
            <span class="ln">{{ i + 1 }}</span><code>{{ line || ' ' }}</code>
          </div>
        </div>
        <template v-if="rollbackLines.length">
          <div class="section-title">回滚命令 · {{ rollbackLines.length }} 行</div>
          <div class="tpl-code">
            <div class="tpl-line" v-for="(line, i) in rollbackLines" :key="i">
              <span class="ln">{{ i + 1 }}</span><code>{{ line || ' ' }}</code>
            </div>
          </div>
        </template>
        <div class="section-title">变量定义 · {{ schemaRows.length }} 项</div>
        <el-table v-if="schemaRows.length" :data="schemaRows" size="small" border>
          <el-table-column prop="key" label="变量名" width="180" />
          <el-table-column prop="title" label="显示名" width="180" />
          <el-table-column prop="type" label="类型" width="100" />
          <el-table-column label="必填" width="70">
            <template #default="{ row }"><el-tag v-if="row.required" type="warning" size="small">必填</el-tag><span v-else>—</span></template>
          </el-table-column>
          <el-table-column prop="description" label="说明" min-width="200" />
          <el-table-column prop="defaultVal" label="默认值" width="120" />
          <el-table-column prop="enumText" label="选项" min-width="160" />
        </el-table>
        <div v-else class="empty-hint" style="padding:12px">该模板未定义变量</div>
      </template>
      <template #footer>
        <el-button @click="cancelTemplate">取消选择</el-button>
        <el-button type="primary" @click="tplPreviewVisible = false">使用此模板</el-button>
      </template>
    </el-dialog>

    <!-- 预演命令全屏查看：点击命令框放大，逐行展示，可取消关闭 -->
    <el-dialog v-model="dryPreviewVisible" fullscreen
               :title="`预演命令全屏查看 · ${dryPreviewItem?.device_name || ''}`" class="tpl-fullscreen">
      <template v-if="dryPreviewItem">
        <div class="tpl-meta">
          <el-tag type="primary" effect="plain">{{ dryPreviewItem.commands?.length || 0 }} 条命令</el-tag>
          <span class="muted">下列为预演渲染结果，尚未下发到设备；确认无误后返回勾选并执行。</span>
        </div>
        <div class="tpl-code">
          <div class="tpl-line" v-for="(c, i) in dryPreviewItem.commands" :key="i">
            <span class="ln">{{ i + 1 }}</span><code>{{ c }}</code>
          </div>
        </div>
        <div v-if="dryPreviewItem.diff" class="section-title">配置 Diff 预览</div>
        <div v-if="dryPreviewItem.diff" class="tpl-code" style="max-height:30vh">{{ dryPreviewItem.diff }}</div>
      </template>
      <template #footer>
        <el-button @click="dryPreviewVisible = false">取消</el-button>
        <el-button type="primary" @click="dryPreviewVisible = false">返回预演</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { CircleCheckFilled, CircleCloseFilled, Loading, ZoomIn } from '@element-plus/icons-vue'
import { api } from '../api'
import { useAppStore } from '../store'
import StatusTag from '../components/StatusTag.vue'

const store = useAppStore()
const isAdmin = computed(() => store.role === 'admin')
const roleLabel = computed(() => ({ observer: '观察者', operator: '操作员', admin: '管理员' } as any)[store.role] || store.role)

const step = ref(0)
const templates = ref<any[]>([])
const categories = ref<any[]>([])
const tplKeyword = ref('')
const tplCategory = ref('')
const tplTableRef = ref<any>(null)
const tplPreviewVisible = ref(false)
const previewTpl = ref<any>(null)
const selectedTemplate = ref<any>(null)
const devices = ref<any[]>([])
const groups = ref<any[]>([])
const selectedGroups = ref<number[]>([])
const selectedDevices = ref<any[]>([])
const deviceKeyword = ref('')
const variables = ref<Record<string, string>>({})
const concurrency = ref(5)
const mode = ref('gray')
const dangerEnabled = ref(false)
const dangerThreshold = ref(20)
const confirmed = ref(false)
const dryResult = ref<any>(null)
const dryPreviewVisible = ref(false)
const dryPreviewItem = ref<any>(null)
const jobId = ref<number | null>(null)
// 第五步直接看结果：提交后轮询作业，失败当场给出原因，不必再回列表点详情
const execState = ref<any>(null)
let execTimer: number | null = null
const execRunning = computed(() => !!execState.value
  && ['pending', 'confirmed', 'running'].includes(execState.value.status))
const execOk = computed(() => execState.value?.status === 'success')
const firstError = computed(() => (execState.value?.items || []).find((i: any) => i.error)?.error || '')
const executeEnabled = computed(() => isAdmin.value)

const filteredDevices = computed(() => {
  if (!deviceKeyword.value) return devices.value
  const k = deviceKeyword.value.toLowerCase()
  return devices.value.filter((d) => d.name.toLowerCase().includes(k) || d.mgmt_ip.includes(k))
})

const filteredTemplates = computed(() => templates.value.filter((t) => {
  const kw = tplKeyword.value.trim().toLowerCase()
  return (!kw || `${t.name} ${t.description || ''} ${t.vendor || ''} ${t.role || ''}`.toLowerCase().includes(kw))
    && (!tplCategory.value || t.category === tplCategory.value)
}))
const bodyLines = computed(() => String(previewTpl.value?.body || '').split('\n'))
const rollbackLines = computed(() => {
  const s = String(previewTpl.value?.rollback_body || '').replace(/\n$/, '')
  return s ? s.split('\n') : []
})
const schemaRows = computed(() => {
  const props = previewTpl.value?.schema?.properties || {}
  const required: string[] = previewTpl.value?.schema?.required || []
  return Object.entries(props).map(([key, raw]: [string, any]) => ({
    key, title: raw?.title || '', type: raw?.type || 'string',
    required: required.includes(key), description: raw?.description || '',
    defaultVal: raw?.default === undefined ? '' : String(raw.default),
    enumText: Array.isArray(raw?.enum) ? raw.enum.map(String).join(', ') : '',
  }))
})

function categoryName(key: string) { return categories.value.find(c => c.key === key)?.name || key }
function vendorName(v: string) { return v === 'huawei' ? '华为' : v === 'h3c' ? 'H3C' : v === 'all' ? '通用' : v }
function onTemplateSelect(row: any) {
  selectedTemplate.value = row
  if (row) openPreview(row)
}
function openPreview(row: any) {
  if (!row) return
  previewTpl.value = row
  tplPreviewVisible.value = true
}
function openDryPreview(it: any) {
  if (!it) return
  dryPreviewItem.value = it
  dryPreviewVisible.value = true
}
function cancelTemplate() {
  selectedTemplate.value = null
  tplTableRef.value?.setCurrentRow(null)
  tplPreviewVisible.value = false
}

function applyGroups() {
  if (!selectedGroups.value.length) return
  const ids = new Set(selectedGroups.value)
  const matched = devices.value.filter((d) => (d.group_ids || []).some((g: number) => ids.has(g)))
  selectedDevices.value = matched
}

async function nextStep() {
  if (step.value === 0 && !selectedTemplate.value) { ElMessage.warning('请选择模板'); return }
  if (step.value === 1 && !selectedDevices.value.length) { ElMessage.warning('请选择目标设备'); return }
  if (step.value === 2) {
    if (selectedTemplate.value?.schema?.required) {
      for (const k of selectedTemplate.value.schema.required) {
        if (!variables.value[k]) { ElMessage.warning(`请填写必填变量 ${k}`); return }
      }
    }
    if (!jobId.value) {
      // 创建作业
      const res = await api.post('/api/jobs', {
        template_id: selectedTemplate.value.id,
        device_ids: selectedDevices.value.map((d) => d.id),
        variables: variables.value, concurrency: concurrency.value,
        mode: mode.value, danger_enabled: dangerEnabled.value,
      })
      jobId.value = res.job_id
      if (res.reused) {
        ElMessage.info(`已复用 60 秒内相同参数的作业 #${res.job_id}，未重复创建`)
      }
      // 后端会剔除没有凭证/正在跑作业的设备，必须让用户看见剔除了谁
      if (res.blockers?.length) {
        await ElMessageBox.alert(res.blockers.join('\n'), '以下设备已跳过', {
          type: 'warning', confirmButtonText: '知道了',
        })
      }
      if (res.need_confirm) {
        await ElMessage.warning(`本次影响 ${res.device_count} 台，超过阈值，请谨慎核对`)
      }
    }
  }
  step.value++
}

/** 回退到上一步：丢弃已建作业，改完参数重新提交，避免拿旧命令执行新配置。 */
function prevStep() {
  if (step.value === 3) { jobId.value = null; dryResult.value = null; confirmed.value = false }
  step.value--
}

async function doDryRun() {
  if (!jobId.value) return
  dryResult.value = await api.post(`/api/jobs/${jobId.value}/dryrun`)
}
async function doExecute() {
  if (!jobId.value || !dryResult.value) return
  await api.post(`/api/jobs/${jobId.value}/confirm`, { token: dryResult.value.token })
  await api.post(`/api/jobs/${jobId.value}/execute`)
  step.value = 4
  execState.value = null
  startExecPoll()
}

/** 第五步轮询作业：跑完立刻显示成功/失败台数与失败原因。 */
function startExecPoll() {
  stopExecPoll()
  execTimer = window.setInterval(async () => {
    if (!jobId.value) return
    try {
      const d = await api.get(`/api/jobs/${jobId.value}`)
      execState.value = d
      if (!['pending', 'confirmed', 'running'].includes(d.status)) stopExecPoll()
    } catch { /* 轮询失败下次再试 */ }
  }, 1500)
}
function stopExecPoll() {
  if (execTimer) { window.clearInterval(execTimer); execTimer = null }
}
/** 失败后重来：回到预演步骤，可改变量后重新生成预演。 */
function retryJob() {
  stopExecPoll()
  step.value = 3
  dryResult.value = null
  confirmed.value = false
  jobId.value = null
  execState.value = null
}

onUnmounted(stopExecPoll)

onMounted(async () => {
  const [tpls, cats] = await Promise.all([
    api.get('/api/templates'),
    api.get('/api/templates/categories'),
  ])
  templates.value = tpls
  categories.value = cats
  devices.value = (await api.get('/api/assets?size=200')).items
  groups.value = await api.get('/api/assets/groups')
})
</script>

<style scoped>
.tpl-fullscreen :deep(.el-dialog__body) { padding-top: 8px; }
.tpl-meta { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 6px; }
.tpl-code {
  background: #111827; color: #e5e7eb; border-radius: 6px;
  padding: 14px 18px; font-family: Consolas, Monaco, monospace;
  font-size: 14px; line-height: 1.8; max-height: 44vh; overflow: auto;
}
.tpl-line { display: flex; gap: 14px; white-space: pre-wrap; word-break: break-all; }
.tpl-line .ln { color: #64748b; min-width: 30px; text-align: right; user-select: none; }
.tpl-line code { font-family: inherit; color: #e5e7eb; }
.dry-cmd { cursor: zoom-in; transition: outline-color .15s; outline: 1px solid transparent; }
.dry-cmd:hover { outline-color: var(--primary); }
.exec-panel { text-align: center; padding: 32px 20px 12px; }
.exec-title { font-size: 17px; font-weight: 600; margin-top: 14px; }
.exec-sub { color: var(--text-sub, #6b7280); margin-top: 8px; font-size: 13px; }
.exec-sub b { color: var(--text-main, #1f2733); }
</style>
