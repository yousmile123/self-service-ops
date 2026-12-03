<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">下发向导</div>
        <div class="page-subtitle">选模板 → 选目标 → 配变量 → 预演确认 → 执行</div>
      </div>
      <el-button @click="$router.push('/deploy')">返回作业中心</el-button>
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
          <el-table :data="templates" size="small" highlight-current-row
                    @current-change="(r:any) => selectedTemplate = r">
            <el-table-column prop="name" label="模板名称" min-width="200" />
            <el-table-column prop="vendor" label="厂商" width="90">
              <template #default="{ row }">{{ row.vendor === 'huawei' ? '华为 VRP' : '华三 Comware' }}</template>
            </el-table-column>
            <el-table-column prop="role" label="角色" width="90" />
            <el-table-column prop="version" label="版本" width="80">
              <template #default="{ row }">v{{ row.version }}</template>
            </el-table-column>
            <el-table-column prop="description" label="说明" min-width="200" />
          </el-table>
          <div v-if="selectedTemplate" class="code-block" style="margin-top:12px;max-height:140px">{{ selectedTemplate.body }}</div>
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
              <template #default="{ row }">{{ row.vendor === 'huawei' ? '华为' : '华三' }}</template>
            </el-table-column>
            <el-table-column prop="role" label="角色" width="80">
              <template #default="{ row }">{{ ({core:'核心',agg:'汇聚',access:'接入'} as any)[row.role] || row.role }}</template>
            </el-table-column>
            <el-table-column prop="room" label="机房" width="100" />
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
            <div class="section-title">逐台命令预览（前 20 台）</div>
            <div v-for="it in dryResult.items" :key="it.device_id" style="margin-bottom:8px">
              <div style="font-weight:600;font-size:12px;margin-bottom:4px">{{ it.device_name }}</div>
              <div class="code-block" style="max-height:120px">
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
          <div style="text-align:center;padding:40px">
            <el-icon size="48" color="#2E9E5B"><CircleCheckFilled /></el-icon>
            <div style="font-size:16px;font-weight:600;margin-top:16px">作业已提交</div>
            <div style="color:var(--text-sub);margin-top:8px">作业 #{{ jobId }} 正在异步执行，可在作业中心查看实时进度</div>
            <el-button type="primary" style="margin-top:20px" @click="$router.push('/deploy')">前往作业中心</el-button>
          </div>
        </div>
      </div>

      <div class="wizard-footer" v-if="step < 4">
        <el-button v-if="step > 0" @click="step--">上一步</el-button>
        <el-button v-if="step < 3" type="primary" @click="nextStep">下一步</el-button>
        <el-button v-if="step === 3" type="danger" :disabled="!dryResult || !confirmed" @click="doExecute">
          确认并执行
        </el-button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { CircleCheckFilled } from '@element-plus/icons-vue'
import { api } from '../api'
import StatusTag from '../components/StatusTag.vue'

const step = ref(0)
const templates = ref<any[]>([])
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
const jobId = ref<number | null>(null)

const filteredDevices = computed(() => {
  if (!deviceKeyword.value) return devices.value
  const k = deviceKeyword.value.toLowerCase()
  return devices.value.filter((d) => d.name.toLowerCase().includes(k) || d.mgmt_ip.includes(k))
})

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
    // 创建作业
    const res = await api.post('/api/jobs', {
      template_id: selectedTemplate.value.id,
      device_ids: selectedDevices.value.map((d) => d.id),
      variables: variables.value, concurrency: concurrency.value,
      mode: mode.value, danger_enabled: dangerEnabled.value,
    })
    jobId.value = res.job_id
    if (res.need_confirm) {
      await ElMessage.warning(`本次影响 ${res.device_count} 台，超过阈值，请谨慎核对`)
    }
  }
  step.value++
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
}

onMounted(async () => {
  templates.value = await api.get('/api/templates')
  devices.value = (await api.get('/api/assets?size=200')).items
  groups.value = await api.get('/api/assets/groups')
})
</script>
