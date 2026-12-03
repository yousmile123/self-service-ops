<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">资源管理</div>
        <div class="page-subtitle">设备与分组的唯一台账 · 支持单台录入与 Excel 批量纳管</div>
      </div>
      <div class="toolbar">
        <el-button :icon="Download" @click="downloadImportTemplate">下载导入模板</el-button>
        <el-button :icon="Upload" @click="openImport">批量导入</el-button>
        <el-button type="primary" :icon="Plus" @click="openCreate">新增设备</el-button>
      </div>
    </div>

    <!-- 快速上手：把常用操作显式告诉用户 -->
    <div v-if="showQuickstart" class="quickstart">
      <button class="quickstart-close" @click="showQuickstart = false">收起引导</button>
      <div class="quickstart-step" @click="downloadImportTemplate">
        <div class="step-no">1</div>
        <div class="step-main">
          <div class="step-title">下载标准模板</div>
          <div class="step-desc">含设备属性与 SSH 登录账号/密码列，填写即纳管</div>
        </div>
        <el-icon class="step-go"><Right /></el-icon>
      </div>
      <div class="quickstart-step" @click="openImport">
        <div class="step-no">2</div>
        <div class="step-main">
          <div class="step-title">填写并上传，解析预览</div>
          <div class="step-desc">先预览校验结果，确认无误才写入台账</div>
        </div>
        <el-icon class="step-go"><Right /></el-icon>
      </div>
      <div class="quickstart-step" @click="openCreate">
        <div class="step-no">3</div>
        <div class="step-main">
          <div class="step-title">只需一台？直接新增</div>
          <div class="step-desc">填写设备名、管理 IP 与 SSH 账号密码即可纳管</div>
        </div>
        <el-icon class="step-go"><Right /></el-icon>
      </div>
    </div>

    <div class="kpi-row" style="grid-template-columns:repeat(4,1fr)">
      <div class="kpi-card">
        <div class="k-head"><span class="k-label">设备总数</span><el-icon class="k-icon"><Monitor /></el-icon></div>
        <div class="k-value">{{ stats.total || 0 }}</div>
        <div class="k-sub">华为 {{ stats.huawei || 0 }} · 华三 {{ stats.h3c || 0 }}</div>
      </div>
      <div class="kpi-card">
        <div class="k-head"><span class="k-label">在线设备</span><el-icon class="k-icon"><CircleCheck /></el-icon></div>
        <div class="k-value state-normal">{{ stats.online || 0 }}</div>
        <div class="k-sub">离线 {{ stats.offline || 0 }} 台</div>
      </div>
      <div class="kpi-card">
        <div class="k-head"><span class="k-label">已纳管</span><el-icon class="k-icon"><Connection /></el-icon></div>
        <div class="k-value">{{ stats.managed || 0 }}</div>
        <div class="k-sub">已关联可用凭证</div>
      </div>
      <div class="kpi-card">
        <div class="k-head"><span class="k-label">在线率</span><el-icon class="k-icon"><TrendCharts /></el-icon></div>
        <div class="k-value">{{ stats.online_rate || 0 }}%</div>
        <div class="k-sub">基于当前去重台账</div>
      </div>
    </div>

    <div class="page-card" style="padding:16px">
      <div class="toolbar" style="margin-bottom:14px">
        <el-input v-model="keyword" placeholder="搜索设备名 / 管理 IP / 序列号" clearable style="width:260px"
                  :prefix-icon="Search" @keyup.enter="load" @clear="load" />
        <el-select v-model="groupId" placeholder="全部分组" clearable style="width:170px" @change="load">
          <el-option v-for="g in groups" :key="g.id" :label="g.name" :value="g.id" />
        </el-select>
        <el-button :icon="Search" @click="load">查询</el-button>
        <span style="flex:1"></span>
        <span class="muted" style="margin-right:0">共 {{ total }} 台设备</span>
        <el-tooltip content="刷新列表" placement="top">
          <el-button :icon="Refresh" circle @click="load" />
        </el-tooltip>
      </div>

      <el-table :data="rows" size="small" v-loading="loading" style="width:100%"
                @row-dblclick="openEdit">
        <el-table-column prop="name" label="设备名" width="150" fixed>
          <template #default="{ row }">
            <span style="color:var(--primary);font-weight:600">{{ row.name }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="mgmt_ip" label="管理 IP" width="120" />
        <el-table-column prop="vendor" label="厂商" width="90">
          <template #default="{ row }">
            <el-tag size="small" effect="plain" :type="row.vendor === 'huawei' ? '' : 'warning'">{{ vendorLabel(row.vendor) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="model" label="型号" width="150" show-overflow-tooltip />
        <el-table-column prop="version" label="版本" width="110" show-overflow-tooltip />
        <el-table-column prop="role" label="角色" width="80">
          <template #default="{ row }">{{ roleLabel(row.role) }}</template>
        </el-table-column>
        <el-table-column prop="room" label="机房" width="100" show-overflow-tooltip />
        <el-table-column prop="rack" label="机柜" width="80" />
        <el-table-column prop="owner" label="责任人" width="90" />
        <el-table-column prop="online" label="状态" width="90">
          <template #default="{ row }"><StatusTag :status="row.online" /></template>
        </el-table-column>
        <el-table-column label="登录账号" width="110">
          <template #default="{ row }">
            <span v-if="row.credential_username">{{ row.credential_username }}</span>
            <el-tag v-else size="small" type="warning" effect="plain">未配置</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="纳管" width="80">
          <template #default="{ row }">
            <el-tag size="small" effect="plain" :type="row.managed ? 'success' : 'info'">{{ row.managed ? '已纳管' : '未纳管' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="130" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openEdit(row)">编辑</el-button>
            <el-button link type="danger" size="small" @click="remove(row)">删除</el-button>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="台账中还没有设备，先下载模板批量导入，或手动新增一台">
            <el-button type="primary" :icon="Plus" @click="openCreate">新增设备</el-button>
            <el-button :icon="Upload" @click="openImport">批量导入</el-button>
            <el-button :icon="Download" @click="downloadImportTemplate">下载模板</el-button>
          </el-empty>
        </template>
      </el-table>
      <el-pagination v-model:current-page="page" v-model:page-size="size" :total="total"
                     :page-sizes="[10, 20, 50, 100]" layout="total, sizes, prev, pager, next"
                     @change="load" />
    </div>

    <!-- 新增/编辑抽屉：按信息类别分组 -->
    <el-drawer v-model="drawer" :title="editing ? '编辑设备' : '新增设备'" size="600px">
      <el-form :model="form" label-position="top" size="small">
        <div class="form-section">基础信息</div>
        <el-row :gutter="12">
          <el-col :span="12"><el-form-item label="设备名 *"><el-input v-model="form.name" placeholder="如 SW-CORE-01" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item label="管理 IP *"><el-input v-model="form.mgmt_ip" placeholder="如 10.0.0.11" /></el-form-item></el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12"><el-form-item label="厂商">
            <el-select v-model="form.vendor" style="width:100%">
              <el-option label="华为 VRP" value="huawei" />
              <el-option label="华三 Comware" value="h3c" />
            </el-select>
          </el-form-item></el-col>
          <el-col :span="12"><el-form-item label="角色">
            <el-select v-model="form.role" style="width:100%">
              <el-option label="核心" value="core" /><el-option label="汇聚" value="agg" /><el-option label="接入" value="access" />
            </el-select>
          </el-form-item></el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12"><el-form-item label="型号"><el-input v-model="form.model" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item label="版本"><el-input v-model="form.version" /></el-form-item></el-col>
        </el-row>

        <div class="form-section">序列号与物理位置</div>
        <el-row :gutter="12">
          <el-col :span="12"><el-form-item label="序列号"><el-input v-model="form.serial" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item label="带外地址"><el-input v-model="form.oob_ip" /></el-form-item></el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12"><el-form-item label="机房"><el-input v-model="form.room" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item label="机柜 / U位"><el-input v-model="form.rack" placeholder="如 A01 / U12" /></el-form-item></el-col>
        </el-row>

        <div class="form-section">归属与标签</div>
        <el-row :gutter="12">
          <el-col :span="12"><el-form-item label="业务系统"><el-input v-model="form.biz_system" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item label="责任人"><el-input v-model="form.owner" /></el-form-item></el-col>
        </el-row>
        <el-form-item label="分组">
          <el-select v-model="form.group_ids" multiple style="width:100%" placeholder="可多选">
            <el-option v-for="g in groups" :key="g.id" :label="g.name" :value="g.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="标签">
          <el-select v-model="form.tags" multiple filterable allow-create default-first-option style="width:100%" placeholder="输入后回车创建">
            <el-option v-for="t in ['核心','生产','接入','汇聚','测试','备份']" :key="t" :label="t" :value="t" />
          </el-select>
        </el-form-item>
        <div class="form-section">SSH 登录信息（纳管必需，密码加密入库）</div>
        <el-radio-group v-model="form.credential_mode" size="small" style="margin-bottom:10px">
          <el-radio-button value="existing">使用已有凭证</el-radio-button>
          <el-radio-button value="new">直接填写账号密码</el-radio-button>
        </el-radio-group>
        <template v-if="form.credential_mode === 'existing'">
          <el-form-item label="选择凭证">
            <el-select v-model="form.credential_id" clearable style="width:100%" placeholder="从凭证管理中选择">
              <el-option v-for="c in credentials" :key="c.id" :label="`${c.name}（${c.username} :${c.ssh_port}）`" :value="c.id" />
            </el-select>
          </el-form-item>
          <div class="select-hint" v-if="!credentials.length">还没有凭证，请切换到「直接填写账号密码」。</div>
        </template>
        <template v-else>
          <el-row :gutter="12">
            <el-col :span="10"><el-form-item label="凭证名称"><el-input v-model="form.credential_name" placeholder="留空自动生成" /></el-form-item></el-col>
            <el-col :span="8"><el-form-item label="登录账号 *"><el-input v-model="form.ssh_username" placeholder="如 admin" /></el-form-item></el-col>
            <el-col :span="6"><el-form-item label="SSH 端口"><el-input-number v-model="form.ssh_port" :min="1" :max="65535" style="width:100%" /></el-form-item></el-col>
          </el-row>
          <el-row :gutter="12">
            <el-col :span="12"><el-form-item label="登录密码 *"><el-input v-model="form.ssh_password" type="password" show-password placeholder="加密存储，查看需二次确认" /></el-form-item></el-col>
            <el-col :span="12"><el-form-item label="特权密码（可选）"><el-input v-model="form.enable_password" type="password" show-password placeholder="super / enable 提权用" /></el-form-item></el-col>
          </el-row>
        </template>
        <div class="toolbar" style="justify-content:flex-end;margin-bottom:4px">
          <el-button size="small" :loading="testing" :icon="Connection" @click="testDeviceSsh">测试 SSH 连接</el-button>
        </div>

        <div class="form-section">备注</div>
        <el-form-item label="备注"><el-input v-model="form.note" type="textarea" :rows="2" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="drawer = false">取消</el-button>
        <el-button type="primary" @click="save">{{ editing ? '保存修改' : '确认新增' }}</el-button>
      </template>
    </el-drawer>

    <!-- 批量导入：下载模板 → 解析预览 → 确认导入 -->
    <el-dialog v-model="importVisible" title="批量导入设备" width="840px" top="6vh" destroy-on-close>
      <el-steps :active="importStep" finish-status="success" simple style="margin-bottom:18px">
        <el-step title="选择文件" description="下载模板并填写" />
        <el-step title="解析预览" description="核对数据与错误" />
        <el-step title="确认导入" description="写入设备台账" />
      </el-steps>

      <!-- 步骤 1 -->
      <div v-show="importStep === 0">
        <div class="import-drop">
          <el-upload drag :auto-upload="false" :show-file-list="false" accept=".xlsx,.xls" :on-change="onImportFile">
            <el-icon class="upload-icon"><UploadFilled /></el-icon>
            <div class="upload-title">将 Excel 拖到此处，或 <em>点击选择文件</em></div>
            <div class="upload-desc">支持 .xlsx / .xls；模板含「登录账号 / 登录密码 / SSH端口」列，填写后自动生成凭证并纳管</div>
          </el-upload>
        </div>
        <div class="toolbar" style="margin-top:12px">
          <el-button :icon="Download" @click="downloadImportTemplate">下载标准模板</el-button>
          <template v-if="importFile">
            <el-tag type="success" effect="plain">{{ importFile.name }}</el-tag>
            <el-button link type="primary" @click="importFile = null">移除</el-button>
          </template>
          <span style="flex:1"></span>
          <el-button type="primary" :disabled="!importFile" @click="parseExcel">下一步：解析预览</el-button>
        </div>

        <el-collapse v-model="pasteOpen" style="margin-top:14px">
          <el-collapse-item title="没有 Excel？直接粘贴表格数据" name="paste">
            <div class="select-hint">首行为表头：设备名、管理IP、厂商、型号、序列号、机房、机柜、角色、责任人，可追加「登录账号、登录密码、SSH端口」列；Tab 分隔。</div>
            <el-input v-model="importText" type="textarea" :rows="5"
                      placeholder="SW-05	10.0.0.15	huawei	S5735	SN005	A机房	A03	access	王工" />
            <div style="margin-top:8px;text-align:right">
              <el-button size="small" type="primary" :disabled="!importText.trim()" @click="parsePasted">解析粘贴内容</el-button>
            </div>
          </el-collapse-item>
        </el-collapse>
      </div>

      <!-- 步骤 2 -->
      <div v-show="importStep === 1">
        <div class="toolbar" style="margin-bottom:10px">
          <el-tag effect="plain">{{ importSource === 'excel' ? importFile?.name || 'Excel 文件' : '粘贴数据' }}</el-tag>
          <span class="muted" style="margin-right:0">解析出 {{ parsedRows.length }} 条有效设备</span>
          <span style="flex:1"></span>
          <el-button size="small" @click="importStep = 0">重新选择</el-button>
        </div>
        <div v-if="parseErrors.length" class="import-errors">
          <div v-for="(e, i) in parseErrors" :key="i">{{ e }}</div>
        </div>
        <el-table :data="parsedRows" size="small" max-height="330" style="width:100%">
          <el-table-column prop="name" label="设备名" min-width="130" show-overflow-tooltip />
          <el-table-column prop="mgmt_ip" label="管理 IP" width="120" />
          <el-table-column prop="vendor" label="厂商" width="80">
            <template #default="{ row }">{{ vendorLabel(row.vendor) }}</template>
          </el-table-column>
          <el-table-column prop="role" label="角色" width="80">
            <template #default="{ row }">{{ roleLabel(row.role) }}</template>
          </el-table-column>
          <el-table-column prop="model" label="型号" min-width="120" show-overflow-tooltip />
          <el-table-column prop="serial" label="序列号" width="110" show-overflow-tooltip />
          <el-table-column label="登录账号" width="100">
            <template #default="{ row }">{{ row.ssh_username || '—' }}</template>
          </el-table-column>
          <el-table-column label="登录密码" width="90">
            <template #default="{ row }">{{ row.ssh_password ? '已填写' : '—' }}</template>
          </el-table-column>
          <el-table-column prop="room" label="机房" width="90" />
          <el-table-column label="操作" width="70" fixed="right">
            <template #default="{ $index }">
              <el-button link type="danger" size="small" @click="parsedRows.splice($index, 1)">移除</el-button>
            </template>
          </el-table-column>
          <template #empty><el-empty description="没有可导入的数据，请检查模板填写内容" /></template>
        </el-table>
        <div class="wizard-footer">
          <el-button @click="importStep = 0">上一步</el-button>
          <el-button type="primary" :disabled="!parsedRows.length" @click="doImport">确认导入 {{ parsedRows.length }} 台</el-button>
        </div>
      </div>

      <!-- 步骤 3 -->
      <div v-show="importStep === 2" style="padding:8px 0 16px">
        <div class="import-summary">
          <div class="sum-item"><div class="k-label">成功导入</div><div class="sum-num state-normal">{{ importResult?.imported || 0 }}</div></div>
          <div class="sum-item"><div class="k-label">重复跳过</div><div class="sum-num state-attention">{{ importResult?.duplicates?.length || 0 }}</div></div>
          <div class="sum-item"><div class="k-label">错误行</div><div class="sum-num state-abnormal">{{ importResult?.errors?.length || 0 }}</div></div>
        </div>
        <div v-if="importResult?.duplicates?.length" class="import-errors">
          重复的管理 IP / 序列号：{{ importResult.duplicates.join('、') }}
        </div>
        <div v-if="importResult?.errors?.length" class="import-errors">
          <div v-for="(e, i) in importResult.errors" :key="i">{{ e }}</div>
        </div>
        <div class="select-hint">导入结果已同步到设备列表，重复项不会覆盖已有设备。</div>
        <div class="wizard-footer">
          <el-button type="primary" @click="importVisible = false">完成</el-button>
        </div>
      </div>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Search, Refresh, Plus, Download, Upload, Right, Monitor, CircleCheck, Connection, TrendCharts, UploadFilled } from '@element-plus/icons-vue'
import type { UploadRawFile } from 'element-plus'
import { api } from '../api'
import StatusTag from '../components/StatusTag.vue'

const rows = ref<any[]>([])
const stats = ref<any>({})
const groups = ref<any[]>([])
const credentials = ref<any[]>([])
const keyword = ref('')
const groupId = ref<number | null>(null)
const page = ref(1)
const size = ref(20)
const total = ref(0)
const loading = ref(false)
const testing = ref(false)
const showQuickstart = ref(true)
const drawer = ref(false)
const editing = ref(false)
const editId = ref<number | null>(null)

const importVisible = ref(false)
const importStep = ref(0)
const importFile = ref<UploadRawFile | null>(null)
const importSource = ref<'excel' | 'paste'>('excel')
const parsedRows = ref<any[]>([])
const parseErrors = ref<string[]>([])
const importResult = ref<any>(null)
const importText = ref('')
const pasteOpen = ref<string[]>([])

const emptyForm = () => ({
  name: '', mgmt_ip: '', oob_ip: '', vendor: 'huawei', model: '', version: '', serial: '',
  room: '', rack: '', u_position: '', role: 'access', biz_system: '', owner: '',
  tags: [] as string[], group_ids: [] as number[], credential_id: null as number | null, note: '',
  credential_mode: 'new' as 'existing' | 'new',
  credential_name: '', ssh_username: '', ssh_password: '', ssh_port: 22,
  enable_password: '', ssh_timeout: 30, ssh_retries: 2,
})
const form = reactive(emptyForm())

function vendorLabel(v: string) { return v === 'huawei' ? '华为' : v === 'h3c' ? '华三' : v || '其他' }
function roleLabel(r: string) { return ({ core: '核心', agg: '汇聚', access: '接入' } as any)[r] || r }

async function load() {
  loading.value = true
  try {
    const res = await api.get(`/api/assets?keyword=${encodeURIComponent(keyword.value)}&group_id=${groupId.value || ''}&page=${page.value}&size=${size.value}`)
    rows.value = res.items
    total.value = res.total
    stats.value = await api.get('/api/assets/stats')
  } finally { loading.value = false }
}
async function loadMeta() {
  groups.value = await api.get('/api/assets/groups')
  credentials.value = await api.get('/api/credentials')
}
function openCreate() {
  editing.value = false; editId.value = null
  Object.assign(form, emptyForm())
  drawer.value = true
}
async function openEdit(row: any) {
  editing.value = true; editId.value = row.id
  const d = await api.get(`/api/assets/${row.id}`)
  Object.assign(form, emptyForm(), {
    name: d.name, mgmt_ip: d.mgmt_ip, oob_ip: d.oob_ip, vendor: d.vendor, model: d.model,
    version: d.version, serial: d.serial, room: d.room, rack: d.rack, u_position: d.u_position,
    role: d.role, biz_system: d.biz_system, owner: d.owner, tags: d.tags || [],
    group_ids: d.group_ids || [], credential_id: d.credential_id, note: d.note,
    credential_mode: d.credential_id ? 'existing' : 'new',
  })
  drawer.value = true
}
function devicePayload() {
  const payload: any = { ...form }
  if (form.credential_mode === 'existing') {
    // 明确清空内联字段，避免后端误判为新建凭证
    payload.ssh_username = ''; payload.ssh_password = ''; payload.enable_password = ''
  } else {
    payload.credential_id = null
  }
  return payload
}
async function testDeviceSsh() {
  if (!form.mgmt_ip?.trim()) { ElMessage.warning('请先填写管理 IP'); return }
  const payload: any = { host: form.mgmt_ip.trim(), vendor: form.vendor }
  if (form.credential_mode === 'existing') {
    if (!form.credential_id) { ElMessage.warning('请先选择一个凭证'); return }
    payload.credential_id = form.credential_id
  } else {
    if (!form.ssh_username?.trim() || !form.ssh_password) { ElMessage.warning('请填写登录账号和密码'); return }
    Object.assign(payload, {
      username: form.ssh_username, password: form.ssh_password,
      enable_password: form.enable_password, ssh_port: form.ssh_port, timeout: 15,
    })
  }
  testing.value = true
  try {
    const res = await api.post('/api/credentials/test', payload)
    if (res.ok) {
      await ElMessageBox.alert(res.output || 'SSH 登录成功', '连接成功', { type: 'success' })
    } else {
      await ElMessageBox.alert(res.error || 'SSH 连接失败', '连接失败', { type: 'error' })
    }
  } catch { /* api 已提示 */ } finally { testing.value = false }
}
async function save() {
  if (!form.name?.trim() || !form.mgmt_ip?.trim()) { ElMessage.warning('设备名与管理 IP 为必填项'); return }
  if (!/^[0-9A-Fa-f:.]+$/.test(form.mgmt_ip.trim())) { ElMessage.warning('管理 IP 格式看起来不正确'); return }
  if (form.credential_mode === 'new' && (!form.ssh_username?.trim() || !form.ssh_password)) {
    ElMessage.warning('SSH 登录账号和密码必填；或切换为「使用已有凭证」')
    return
  }
  if (form.credential_mode === 'existing' && !form.credential_id) {
    ElMessage.warning('请选择凭证，或切换为「直接填写账号密码」')
    return
  }
  const payload = devicePayload()
  if (editing.value && editId.value) {
    await api.put(`/api/assets/${editId.value}`, payload)
    ElMessage.success('设备信息已更新')
  } else {
    await api.post('/api/assets', payload)
    ElMessage.success('设备已新增并纳管')
  }
  drawer.value = false
  load()
}
async function remove(row: any) {
  await ElMessageBox.confirm(`确认删除设备 ${row.name}？（软删除，历史作业保留）`, '删除确认', { type: 'warning' })
  await api.delete(`/api/assets/${row.id}`)
  ElMessage.success('已删除')
  load()
}

function resetImport() {
  importStep.value = 0
  importFile.value = null
  importSource.value = 'excel'
  parsedRows.value = []
  parseErrors.value = []
  importResult.value = null
}
function openImport() { resetImport(); importVisible.value = true }
function onImportFile(file: UploadRawFile) {
  importFile.value = file
  parsedRows.value = []
  parseErrors.value = []
  importSource.value = 'excel'
}
async function parseExcel() {
  if (!importFile.value) return
  try {
    const res = await api.upload('/api/templates/parse/device-import', importFile.value)
    parsedRows.value = res.rows || []
    parseErrors.value = res.errors || []
    importStep.value = 1
    if (!parsedRows.value.length) ElMessage.warning('未解析到有效设备，请检查 Excel 内容')
  } catch { /* api 已提示 */ }
}
function normalizeRow(obj: any) {
  obj.vendor = obj.vendor === '华三' || obj.vendor === 'H3C' ? 'h3c' : (obj.vendor === '华为' ? 'huawei' : (obj.vendor || 'huawei'))
  obj.role = ({ '核心': 'core', '汇聚': 'agg', '接入': 'access' } as any)[obj.role] || obj.role || 'access'
  if (obj.ssh_port !== undefined && obj.ssh_port !== '') obj.ssh_port = Number(obj.ssh_port) || 22
  return obj
}
function parsePasted() {
  const lines = importText.value.trim().split('\n').filter(Boolean)
  if (lines.length < 2) { ElMessage.warning('至少需要表头 + 1 行数据'); return }
  const headers = lines[0].split('\t').map((h) => h.trim())
  const keyMap: Record<string, string> = {
    '设备名': 'name', '设备名称': 'name', '管理IP': 'mgmt_ip', '管理 IP': 'mgmt_ip',
    '厂商': 'vendor', '型号': 'model', '序列号': 'serial', '机房': 'room',
    '机柜': 'rack', '角色': 'role', '责任人': 'owner', '维护人': 'owner',
    '登录账号': 'ssh_username', '登录密码': 'ssh_password', 'SSH端口': 'ssh_port',
    'SSH 端口': 'ssh_port', '特权密码': 'enable_password', '凭证名称': 'credential_name',
  }
  const list: any[] = []
  const errs: string[] = []
  lines.slice(1).forEach((line, i) => {
    const cells = line.split('\t')
    const obj: any = {}
    headers.forEach((h, j) => { const key = keyMap[h]; if (key) obj[key] = (cells[j] || '').trim() })
    if (!obj.name || !obj.mgmt_ip) { errs.push(`第 ${i + 2} 行：设备名/管理IP 不能为空`); return }
    list.push(normalizeRow(obj))
  })
  parsedRows.value = list
  parseErrors.value = errs
  importSource.value = 'paste'
  importStep.value = 1
}
async function doImport() {
  if (!parsedRows.value.length) { ElMessage.warning('没有可导入的设备'); return }
  try {
    const res = await api.post('/api/assets/import', { rows: parsedRows.value })
    importResult.value = res
    importStep.value = 2
    ElMessage.success(`成功导入 ${res.imported} 台设备`)
    load()
  } catch { /* api 已提示 */ }
}

async function downloadImportTemplate() {
  try { await api.download('/api/templates/download/device-import'); ElMessage.success('模板已开始下载') }
  catch (e: any) { ElMessage.error(e.message) }
}
onMounted(() => { load(); loadMeta() })
</script>
