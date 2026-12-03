<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">合规基线</div>
        <div class="page-subtitle">配置一次采集 · 多规则判定 · 差异与整改建议 · 合规得分</div>
      </div>
      <el-button type="primary" @click="openRun">发起比对</el-button>
    </div>

    <el-row :gutter="12">
      <el-col :span="12">
        <div class="page-card" style="padding:16px">
          <div class="section-title">
            基线库
            <span class="muted">点击基线查看规则</span>
          </div>
          <el-table :data="baselines" size="small" highlight-current-row @current-change="selectBaseline">
            <el-table-column prop="id" label="#" width="45" />
            <el-table-column prop="name" label="基线名称" min-width="180" />
            <el-table-column prop="vendor" label="厂商" width="80" />
            <el-table-column prop="version" label="版本" width="60" />
            <el-table-column label="规则数" width="75">
              <template #default="{ row }">{{ row.rule_count }}</template>
            </el-table-column>
            <el-table-column label="状态" width="80">
              <template #default="{ row }">
                <el-tag size="small" :type="row.enabled ? 'success' : 'info'">{{ row.enabled ? '启用' : '停用' }}</el-tag>
              </template>
            </el-table-column>
          </el-table>
        </div>
      </el-col>
      <el-col :span="12">
        <div class="page-card" style="padding:16px">
          <div class="section-title">
            比对批次
            <span class="muted">自动刷新</span>
          </div>
          <el-table :data="runs" size="small" highlight-current-row @current-change="selectRun">
            <el-table-column prop="id" label="#" width="45" />
            <el-table-column label="状态" width="90">
              <template #default="{ row }"><StatusTag :status="row.status" /></template>
            </el-table-column>
            <el-table-column prop="baseline_name" label="基线" min-width="150" show-overflow-tooltip />
            <el-table-column prop="total" label="设备" width="60" />
            <el-table-column label="得分" width="70">
              <template #default="{ row }">
                <span :class="row.score >= 80 ? 'state-normal' : row.score >= 60 ? 'state-attention' : 'state-abnormal'">{{ row.score }}</span>
              </template>
            </el-table-column>
            <el-table-column label="创建" width="140">
              <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
            </el-table-column>
          </el-table>
        </div>
      </el-col>
    </el-row>

    <!-- 规则清单 -->
    <div class="page-card" style="padding:16px;margin-top:12px">
      <div class="section-title">
        检查规则
        <span class="muted" v-if="currentBaseline">{{ currentBaseline.name }}</span>
        <el-button v-if="currentBaseline" size="small" style="margin-left:auto" @click="ruleVisible = true">新增规则</el-button>
      </div>
      <el-table :data="rules" size="small" v-if="currentBaseline">
        <el-table-column prop="id" label="#" width="45" />
        <el-table-column prop="name" label="检查项" min-width="180" />
        <el-table-column label="判定方式" width="110">
          <template #default="{ row }">{{ checkLabel(row.check_type) }}</template>
        </el-table-column>
        <el-table-column prop="expect" label="期望 / 表达式" min-width="200" show-overflow-tooltip />
        <el-table-column label="等级" width="80">
          <template #default="{ row }"><el-tag size="small" :type="sevType(row.severity)">{{ sevLabel(row.severity) }}</el-tag></template>
        </el-table-column>
        <el-table-column label="操作" width="70">
          <template #default="{ row }">
            <el-button link type="danger" size="small" @click="deleteRule(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-else class="empty-hint">请在上方选择一个基线</div>
    </div>

    <!-- 比对结果 -->
    <div class="page-card" style="padding:16px;margin-top:12px" v-if="detail">
      <div class="section-title">
        比对结果 · #{{ detail.id }}
        <el-button size="small" style="margin-left:auto" @click="openReport">查看 HTML 报告</el-button>
      </div>
      <div class="kpi-row" style="grid-template-columns:repeat(4,1fr);margin-bottom:12px">
        <div class="kpi-card"><div class="k-label">合规得分</div><div class="k-value">{{ detail.score }}</div></div>
        <div class="kpi-card"><div class="k-label">通过</div><div class="k-value state-normal">{{ detail.passed }}</div></div>
        <div class="kpi-card"><div class="k-label">不合规</div><div class="k-value state-abnormal">{{ detail.failed }}</div></div>
        <div class="kpi-card"><div class="k-label">不可达</div><div class="k-value state-unreachable">{{ detail.unreachable }}</div></div>
      </div>
      <el-table :data="filteredResults" size="small" style="width:100%">
        <el-table-column prop="device_name" label="设备" width="140" />
        <el-table-column prop="rule_name" label="检查项" width="180" />
        <el-table-column label="等级" width="75">
          <template #default="{ row }"><el-tag size="small" :type="sevType(row.severity)">{{ sevLabel(row.severity) }}</el-tag></template>
        </el-table-column>
        <el-table-column label="结论" width="85">
          <template #default="{ row }">
            <el-tag size="small" :type="row.state === 'pass' ? 'success' : row.state === 'fail' ? 'danger' : 'info'">
              {{ row.state === 'pass' ? '通过' : row.state === 'fail' ? '不合规' : '不可达' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="actual" label="实测" width="180" show-overflow-tooltip />
        <el-table-column prop="message" label="判定说明" min-width="200" show-overflow-tooltip />
        <el-table-column label="整改建议" min-width="200">
          <template #default="{ row }">
            <span v-if="row.fix_command" class="code-inline" :title="row.fix_command">{{ row.fix_command.split('\n')[1] || row.fix_command.split('\n')[0] }}</span>
            <span v-else>—</span>
          </template>
        </el-table-column>
      </el-table>
      <div style="margin-top:10px">
        <el-radio-group v-model="resultFilter" size="small">
          <el-radio-button value="all">全部</el-radio-button>
          <el-radio-button value="fail">仅不合规</el-radio-button>
          <el-radio-button value="pass">仅通过</el-radio-button>
        </el-radio-group>
      </div>
    </div>

    <!-- 发起比对 -->
    <el-dialog v-model="runVisible" title="发起基线比对" width="540px">
      <el-form label-position="top" size="small">
        <el-form-item label="合规基线">
          <el-select v-model="runForm.baseline_id" style="width:100%">
            <el-option v-for="b in baselines" :key="b.id" :label="`${b.name} (${b.rule_count} 项)`" :value="b.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="比对设备">
          <el-select v-model="runForm.device_ids" multiple filterable style="width:100%" placeholder="选择设备">
            <el-option v-for="d in devices" :key="d.id" :label="`${d.name} (${d.mgmt_ip})`" :value="d.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="并发数"><el-input-number v-model="runForm.concurrency" :min="1" :max="30" style="width:100%" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="runVisible = false">取消</el-button>
        <el-button type="primary" @click="submitRun">提交比对</el-button>
      </template>
    </el-dialog>

    <!-- 新增规则 -->
    <el-dialog v-model="ruleVisible" title="新增检查规则" width="540px">
      <el-form :model="ruleForm" label-position="top" size="small">
        <el-form-item label="检查项名称"><el-input v-model="ruleForm.name" /></el-form-item>
        <el-form-item label="判定方式">
          <el-select v-model="ruleForm.check_type" style="width:100%">
            <el-option label="配置包含（presence）" value="presence" />
            <el-option label="配置不包含（absence）" value="absence" />
            <el-option label="正则匹配（regex）" value="regex" />
            <el-option label="最低版本（version_min）" value="version_min" />
          </el-select>
        </el-form-item>
        <el-form-item label="期望文本 / 表达式"><el-input v-model="ruleForm.expect" /></el-form-item>
        <el-form-item label="风险等级">
          <el-select v-model="ruleForm.severity" style="width:100%">
            <el-option label="高" value="high" /><el-option label="中" value="medium" /><el-option label="低" value="low" />
          </el-select>
        </el-form-item>
        <el-form-item label="整改命令（可多行）"><el-input v-model="ruleForm.fix_command" type="textarea" :rows="3" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="ruleVisible = false">取消</el-button>
        <el-button type="primary" @click="saveRule">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '../api'
import StatusTag from '../components/StatusTag.vue'

const baselines = ref<any[]>([])
const runs = ref<any[]>([])
const rules = ref<any[]>([])
const devices = ref<any[]>([])
const detail = ref<any>(null)
const currentBaseline = ref<any>(null)
const runVisible = ref(false)
const ruleVisible = ref(false)
const resultFilter = ref('all')
const runForm = ref({ baseline_id: 1, device_ids: [] as number[], concurrency: 10 })
const ruleForm = ref({ name: '', check_type: 'presence', expect: '', severity: 'medium', fix_command: '' })
let timer: number | undefined

const filteredResults = computed(() => {
  if (!detail.value) return []
  if (resultFilter.value === 'all') return detail.value.results
  return detail.value.results.filter((r: any) => r.state === resultFilter.value)
})

function formatTime(t: string) { return t ? t.replace('T', ' ').slice(0, 19) : '' }
function checkLabel(t: string) {
  return ({ presence: '配置包含', absence: '配置不包含', regex: '正则匹配', version_min: '最低版本' } as any)[t] || t
}
function sevLabel(s: string) { return ({ high: '高', medium: '中', low: '低' } as any)[s] || s }
function sevType(s: string) { return s === 'high' ? 'danger' : s === 'medium' ? 'warning' : 'info' }

async function loadBaselines() {
  baselines.value = await api.get('/api/compliance/baselines')
}
async function loadRuns() {
  const res = await api.get('/api/compliance/runs?page=1&size=20')
  runs.value = res.items
}
async function selectBaseline(row: any) {
  if (!row) return
  currentBaseline.value = row
  rules.value = await api.get(`/api/compliance/rules?baseline_id=${row.id}`)
}
async function selectRun(row: any) {
  if (!row) return
  detail.value = await api.get(`/api/compliance/runs/${row.id}`)
  resultFilter.value = 'all'
}
function openRun() {
  runForm.value.baseline_id = currentBaseline.value?.id || baselines.value[0]?.id || 1
  runVisible.value = true
}
async function submitRun() {
  if (!runForm.value.device_ids.length) { ElMessage.warning('请选择比对设备'); return }
  await api.post('/api/compliance/runs', runForm.value)
  ElMessage.success('比对作业已提交')
  runVisible.value = false
  loadRuns()
}
async function saveRule() {
  if (!ruleForm.value.name || !ruleForm.value.expect) { ElMessage.warning('请填写检查项与期望值'); return }
  await api.post('/api/compliance/rules', { ...ruleForm.value, baseline_id: currentBaseline.value.id })
  ElMessage.success('规则已创建')
  ruleVisible.value = false
  selectBaseline(currentBaseline.value)
  loadBaselines()
}
async function deleteRule(row: any) {
  await ElMessageBox.confirm(`确认删除规则「${row.name}」？`, '提示', { type: 'warning' })
  await api.delete(`/api/compliance/rules/${row.id}`)
  ElMessage.success('规则已删除')
  selectBaseline(currentBaseline.value)
  loadBaselines()
}
async function openReport() {
  if (!detail.value) return
  await api.post(`/api/compliance/runs/${detail.value.id}/report`)
  window.open(`/api/compliance/runs/${detail.value.id}/report`, '_blank')
}
onMounted(async () => {
  await loadBaselines()
  loadRuns()
  devices.value = (await api.get('/api/assets?size=200')).items
  if (baselines.value.length) await selectBaseline(baselines.value[0])
  if (runs.value.length) await selectRun(runs.value[0])
  timer = window.setInterval(loadRuns, 8000)
})
onUnmounted(() => { if (timer) clearInterval(timer) })
</script>
