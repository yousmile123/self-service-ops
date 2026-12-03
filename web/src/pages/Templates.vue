<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">模板中心</div>
        <div class="page-subtitle">内置 SNMP / SSH / 配置 / 导入模板 · Jinja2 + JSON Schema · 可下载可上传</div>
      </div>
      <div class="toolbar">
        <el-button @click="exportLibrary">导出模板库</el-button>
        <el-button type="primary" @click="openCreate">新增模板</el-button>
      </div>
    </div>

    <!-- 分类 Tab -->
    <el-tabs v-model="activeCategory" @tab-change="onTabChange" class="tpl-tabs">
      <el-tab-pane v-for="c in categories" :key="c.key" :name="c.key">
        <template #label><span>{{ c.name }}</span><span class="muted">{{ categoryCount(c.key) }}</span></template>
      </el-tab-pane>
    </el-tabs>

    <!-- 导入模板分类：下载区 + 上传解析 -->
    <div v-if="activeCategory === 'import'" class="page-card" style="padding:18px;margin-bottom:12px">
      <div class="section-title">步骤 1 · 下载 Excel 模板</div>
      <div class="select-hint">选一个模板下载，按表头填写；带「设备名称 / 管理IP」的模板用于批量录入资源。</div>
      <div class="download-grid">
        <div class="download-card">
          <div class="d-title">设备批量导入模板</div>
          <div class="d-desc">含表头、示例行、数据字典与厂商/角色下拉校验。填写后用「Excel 导入」上传。</div>
          <el-button size="small" type="primary" plain @click="doDownload('/api/templates/download/device-import')">下载 Excel</el-button>
        </div>
        <div class="download-card">
          <div class="d-title">SNMP 批量配置清单</div>
          <div class="d-desc">设备+SNMP用户+认证/加密密码+网管IP，用于批量填写 SNMP 变量。</div>
          <el-button size="small" type="primary" plain @click="doDownload('/api/templates/download/config-checklist?category=snmp')">下载 Excel</el-button>
        </div>
        <div class="download-card">
          <div class="d-title">SSH 批量配置清单</div>
          <div class="d-desc">设备+管理员用户+密码+来源IP，用于批量填写 SSH 登录变量。</div>
          <el-button size="small" type="primary" plain @click="doDownload('/api/templates/download/config-checklist?category=ssh')">下载 Excel</el-button>
        </div>
      </div>

      <div class="section-title" style="margin-top:18px">步骤 2 · 上传填写好的 Excel（仅预览，不写入台账）</div>
      <div class="toolbar">
        <el-upload
          :auto-upload="false"
          :show-file-list="false"
          accept=".xlsx,.xls"
          :on-change="onUploadChange"
        >
          <el-button size="small">选择 Excel 文件</el-button>
        </el-upload>
        <el-button size="small" @click="parseDevice" :disabled="!uploadFile">解析设备导入表</el-button>
        <el-button size="small" @click="parseChecklist" :disabled="!uploadFile">解析配置清单</el-button>
        <span class="muted" v-if="uploadFile">{{ uploadFile.name }}</span>
      </div>
      <div v-if="parseResult" style="margin-top:10px">
        <div :class="parseResult.errors.length ? 'state-abnormal' : 'state-normal'" style="font-size:12px;margin-bottom:6px">
          有效 {{ parseResult.valid }} 行，错误 {{ parseResult.errors.length }} 项
        </div>
        <div v-if="parseResult.errors.length" class="code-block">
          <div v-for="(e,i) in parseResult.errors" :key="i">{{ e }}</div>
        </div>
        <el-table v-if="parseResult.rows.length" :data="parseResult.rows" size="small" max-height="220" style="margin-top:8px">
          <el-table-column v-for="(_, k) in parseResult.rows[0]" :key="k" :prop="String(k)" :label="String(k)" min-width="120" show-overflow-tooltip />
        </el-table>
      </div>
    </div>

    <el-row :gutter="12">
      <el-col :span="10">
        <div class="page-card" style="padding:16px">
          <div class="section-title">
            模板列表
            <span class="muted">{{ rows.length }} 个</span>
          </div>
          <el-table :data="rows" size="small" highlight-current-row @current-change="selectRow" max-height="520">
            <el-table-column prop="name" label="模板名称" min-width="180">
              <template #default="{ row }">
                <span style="color:var(--primary)">{{ row.name }}</span>
                <el-tag v-if="row.builtin" size="small" type="info" effect="plain" style="margin-left:5px">内置</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="vendor" label="厂商" width="72">
              <template #default="{ row }">{{ vendorLabel(row.vendor) }}</template>
            </el-table-column>
            <el-table-column prop="version" label="版本" width="60">
              <template #default="{ row }">v{{ row.version }}</template>
            </el-table-column>
            <el-table-column label="操作" width="120">
              <template #default="{ row }">
                <el-button link type="primary" size="small" @click.stop="openEdit(row)">编辑</el-button>
                <el-button link type="primary" size="small" @click.stop="downloadTemplate(row)">下载</el-button>
              </template>
            </el-table-column>
          </el-table>
        </div>
      </el-col>
      <el-col :span="14">
        <div class="page-card" style="padding:16px" v-if="current">
          <div class="section-title">
            {{ current.name }}
            <span class="muted">{{ current.description }}</span>
          </div>

          <div v-if="activeCategory === 'import'">
            <div class="empty-hint">导入模板为 Excel 格式说明，请在上方下载区填写。</div>
          </div>
          <div v-else>
            <div class="section-title">
              变量字段
              <span class="muted">{{ currentFields.length }} 个，可自定义字段名与类型</span>
              <el-button link type="primary" size="small" style="margin-left:8px" @click="openEdit(current)">编辑字段</el-button>
            </div>
            <div v-if="currentFields.length" class="field-readonly">
              <div v-for="f in currentFields" :key="f.key" class="field-readonly-row">
                <span class="v-key">{{ f.key }}</span>
                <span class="v-title">{{ f.title || f.description || '自定义字段' }}</span>
                <el-tag size="small" effect="plain">{{ typeLabel(f.type) }}</el-tag>
                <el-tag v-if="f.required" size="small" type="warning" effect="plain">必填</el-tag>
                <span v-if="f.enumText" class="v-extra">选项：{{ f.enumText }}</span>
                <span v-if="f.defaultVal !== ''" class="v-extra">默认：{{ f.defaultVal }}</span>
              </div>
            </div>
            <div v-else class="empty-hint" style="padding:16px">该模板尚未定义变量，点「编辑字段」添加。</div>

            <div class="section-title">命令正文（Jinja2）</div>
            <div class="code-block">{{ current.body }}</div>
            <div v-if="current.rollback_body" class="section-title">回滚命令</div>
            <div v-if="current.rollback_body" class="code-block">{{ current.rollback_body }}</div>

            <div class="section-title">渲染预览</div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:8px">
              <el-input
                v-for="f in currentFields"
                :key="f.key"
                v-model="previewVars[f.key]"
                :placeholder="f.title || f.key"
                size="small"
                style="width:150px"
              />
            </div>
            <el-button size="small" @click="doPreview">渲染预览</el-button>
            <div v-if="previewResult" class="code-block" style="margin-top:10px">
              <div v-if="!previewResult.ok" class="state-abnormal">{{ previewResult.errors.join('; ') }}</div>
              <div v-else v-for="(c,i) in previewResult.commands" :key="i">{{ c }}</div>
            </div>
          </div>
        </div>
        <div class="empty-hint" v-else>选择一个模板查看详情与渲染预览</div>
      </el-col>
    </el-row>

    <!-- 新增/编辑抽屉 -->
    <el-drawer v-model="drawer" :title="editing ? '编辑模板' : '新增模板'" size="720px">
      <el-form :model="form" label-position="top" size="small">
        <el-row :gutter="12">
          <el-col :span="12"><el-form-item label="模板名称"><el-input v-model="form.name" placeholder="如：VLAN 批量开局" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item label="分类">
            <el-select v-model="form.category" style="width:100%">
              <el-option v-for="c in categories" :key="c.key" :label="c.name" :value="c.key" />
            </el-select>
          </el-form-item></el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12"><el-form-item label="适用厂商">
            <el-select v-model="form.vendor" style="width:100%">
              <el-option label="华为 VRP" value="huawei" /><el-option label="华三 Comware" value="h3c" /><el-option label="通用" value="all" />
            </el-select>
          </el-form-item></el-col>
          <el-col :span="12"><el-form-item label="角色"><el-input v-model="form.role" placeholder="all / core / agg / access" /></el-form-item></el-col>
        </el-row>
        <el-form-item label="描述"><el-input v-model="form.description" placeholder="这个模板解决什么问题" /></el-form-item>

        <div class="section-title">
          变量字段（可视化定义）
          <span class="muted">字段名对应 Jinja2 双大括号变量</span>
        </div>
        <div class="select-hint">可自定义字段名、显示名、类型、必填、默认值、下拉选项与正则校验；修改后自动同步到下方 JSON Schema。</div>
        <div class="field-editor">
          <div class="field-head">
            <span>变量名</span><span>显示名</span><span>类型</span><span>必填</span><span>默认值</span><span style="flex:1">选项 / 校验</span><span></span>
          </div>
          <div v-for="(f, i) in fieldRows" :key="i" class="field-row">
            <el-input v-model="f.key" placeholder="vlan_id" :class="{ 'field-invalid': !validKey(f.key) }" />
            <el-input v-model="f.title" placeholder="VLAN ID" />
            <el-select v-model="f.type">
              <el-option label="文本" value="string" /><el-option label="整数" value="integer" />
              <el-option label="数字" value="number" /><el-option label="布尔" value="boolean" />
            </el-select>
            <el-switch v-model="f.required" />
            <el-input v-model="f.defaultVal" :placeholder="f.type === 'boolean' ? 'true / false' : '可选'" :disabled="f.type === 'boolean'" />
            <el-input v-model="f.enumText" placeholder="选项用逗号分隔；正则可填 ^[A-Z]+$" :disabled="f.type === 'boolean'" />
            <el-button link type="danger" :icon="Delete" @click="removeField(i)" />
          </div>
          <div v-if="!fieldRows.length" class="field-empty">还没有变量字段，点下面按钮添加，或从命令正文自动识别。</div>
          <div class="field-actions">
            <el-button size="small" @click="addField">+ 添加字段</el-button>
            <el-button size="small" @click="detectFields">从命令正文识别变量</el-button>
            <span class="muted">{{ fieldRows.length }} 个字段</span>
          </div>
        </div>

        <el-form-item label="变量定义 JSON Schema（可粘贴导入，失焦后同步到上方字段）">
          <el-input v-model="schemaText" type="textarea" :rows="5" class="code-block" @input="onSchemaInput" @blur="syncFieldsFromSchema" />
        </el-form-item>
        <el-form-item label="命令正文（Jinja2）">
          <el-input v-model="form.body" type="textarea" :rows="9" class="code-block" placeholder="system-view&#10;vlan batch {{ vlan_id }}" />
        </el-form-item>
        <el-form-item label="回滚命令正文（可选）">
          <el-input v-model="form.rollback_body" type="textarea" :rows="4" class="code-block" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="drawer = false">取消</el-button>
        <el-button type="primary" @click="save">保存（内容变更自动升版本）</el-button>
      </template>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, watch, nextTick, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { Delete } from '@element-plus/icons-vue'
import { api } from '../api'

type FieldType = 'string' | 'integer' | 'number' | 'boolean'
interface FieldRow {
  key: string
  title: string
  type: FieldType
  required: boolean
  defaultVal: string
  enumText: string
  pattern: string
  description: string
}

const categories = ref<any[]>([])
const activeCategory = ref('config')
const rows = ref<any[]>([])
const current = ref<any>(null)
const previewVars = ref<Record<string, string>>({})
const previewResult = ref<any>(null)
const drawer = ref(false)
const editing = ref(false)
const editId = ref<number | null>(null)
const schemaText = ref('{}')
const form = reactive({ name: '', category: 'config', vendor: 'huawei', role: 'access', body: '', rollback_body: '', description: '' })
const fieldRows = ref<FieldRow[]>([])
const schemaDirty = ref(false)
let loadingSchema = false

// 上传解析
import type { UploadRawFile } from 'element-plus'
const uploadFile = ref<UploadRawFile | null>(null)
const parseResult = ref<any>(null)

function validKey(key: string) { return /^[A-Za-z_][A-Za-z0-9_]*$/.test(key.trim()) }
function typeLabel(t: FieldType) {
  return ({ string: '文本', integer: '整数', number: '数字', boolean: '布尔' } as Record<string, string>)[t] || t
}
function normalizeType(t: any): FieldType {
  return ['integer', 'number', 'boolean'].includes(t) ? t : 'string'
}
function rowsFromSchema(schema: any): FieldRow[] {
  const props = schema?.properties || {}
  const required: string[] = Array.isArray(schema?.required) ? schema.required : []
  return Object.entries(props).map(([key, raw]) => {
    const spec: any = raw || {}
    return {
      key,
      title: spec.title || '',
      type: normalizeType(spec.type),
      required: required.includes(key),
      defaultVal: spec.default === undefined || spec.default === null ? '' : String(spec.default),
      enumText: Array.isArray(spec.enum) ? spec.enum.map(String).join(', ') : '',
      pattern: spec.pattern || '',
      description: spec.description || '',
    }
  })
}
function schemaFromRows(): any {
  const properties: Record<string, any> = {}
  const required: string[] = []
  for (const row of fieldRows.value) {
    const key = row.key.trim()
    if (!key) continue
    const spec: any = { type: row.type }
    if (row.title.trim()) spec.title = row.title.trim()
    if (row.description.trim()) spec.description = row.description.trim()
    if (row.defaultVal !== '') {
      spec.default = row.type === 'boolean'
        ? row.defaultVal === 'true'
        : (row.type === 'integer' || row.type === 'number' ? Number(row.defaultVal) : row.defaultVal)
    }
    const options = row.enumText.split(/[,，]/).map(x => x.trim()).filter(Boolean)
    if (options.length) spec.enum = row.type === 'integer' || row.type === 'number' ? options.map(Number) : options
    if (row.pattern.trim()) spec.pattern = row.pattern.trim()
    properties[key] = spec
    if (row.required) required.push(key)
  }
  return { type: 'object', required, properties }
}
function onSchemaInput() { schemaDirty.value = true }
function syncFieldsFromSchema() {
  if (!schemaDirty.value) return
  let parsed: any
  try { parsed = JSON.parse(schemaText.value) }
  catch { ElMessage.error('JSON Schema 格式错误，已保留原文'); return }
  loadingSchema = true
  fieldRows.value = rowsFromSchema(parsed)
  schemaText.value = JSON.stringify(parsed, null, 2)
  schemaDirty.value = false
  nextTick(() => { loadingSchema = false })
}
watch(fieldRows, () => {
  if (loadingSchema) return
  schemaText.value = JSON.stringify(schemaFromRows(), null, 2)
  schemaDirty.value = false
}, { deep: true })

function emptyField(key = ''): FieldRow {
  return { key, title: '', type: 'string', required: false, defaultVal: '', enumText: '', pattern: '', description: '' }
}
function addField() {
  let n = fieldRows.value.length + 1
  while (fieldRows.value.some(f => f.key === `field${n}`)) n++
  fieldRows.value.push(emptyField(`field${n}`))
}
function removeField(i: number) { fieldRows.value.splice(i, 1) }
function detectFields() {
  const text = `${form.body}\n${form.rollback_body}`
  const names = Array.from(new Set(
    Array.from(text.matchAll(/\{\{\s*([A-Za-z_][A-Za-z0-9_]*)/g)).map(m => m[1])
  ))
  let added = 0
  for (const name of names) {
    if (!fieldRows.value.some(f => f.key === name)) { fieldRows.value.push(emptyField(name)); added++ }
  }
  ElMessage.success(added ? `识别到 ${names.length} 个变量，新增 ${added} 个字段` : `正文中的 ${names.length} 个变量都已定义`)
}
function validateFields(): boolean {
  const seen = new Set<string>()
  for (const f of fieldRows.value) {
    const key = f.key.trim()
    if (!validKey(key)) { ElMessage.error(`变量名「${key || '空'}」不合法：需以字母或下划线开头，只能含字母数字下划线`); return false }
    if (seen.has(key)) { ElMessage.error(`变量名 ${key} 重复`); return false }
    seen.add(key)
    if (f.pattern.trim()) {
      try { new RegExp(f.pattern) } catch { ElMessage.error(`变量 ${key} 的正则表达式不合法`); return false }
    }
    if ((f.type === 'integer' || f.type === 'number') && f.defaultVal !== '' && Number.isNaN(Number(f.defaultVal))) {
      ElMessage.error(`变量 ${key} 的默认值不是有效数字`); return false
    }
  }
  return true
}

const currentFields = computed<FieldRow[]>(() => current.value ? rowsFromSchema(current.value.schema) : [])
function categoryCount(key: string) { return categories.value.find(c => c.key === key)?.count ?? 0 }
function vendorLabel(v: string) { return v === 'huawei' ? '华为' : v === 'h3c' ? '华三' : '通用' }

async function loadCategories() {
  categories.value = await api.get('/api/templates/categories')
}
async function load() {
  rows.value = await api.get(`/api/templates?category=${activeCategory.value}`)
  current.value = null
  if (rows.value.length) selectRow(rows.value[0])
}
function onTabChange() { load() }
function selectRow(row: any) {
  current.value = row
  previewVars.value = {}
  for (const f of rowsFromSchema(row.schema)) previewVars.value[f.key] = f.defaultVal
  previewResult.value = null
}
function openCreate() {
  editing.value = false; editId.value = null
  Object.assign(form, { name: '', category: activeCategory.value === 'import' ? 'config' : activeCategory.value, vendor: 'huawei', role: 'access', body: '', rollback_body: '', description: '' })
  loadingSchema = true
  fieldRows.value = []
  schemaText.value = JSON.stringify(schemaFromRows(), null, 2)
  schemaDirty.value = false
  nextTick(() => { loadingSchema = false })
  drawer.value = true
}
function openEdit(row: any) {
  editing.value = true; editId.value = row.id
  Object.assign(form, { name: row.name, category: row.category, vendor: row.vendor, role: row.role, body: row.body,
    rollback_body: row.rollback_body || '', description: row.description })
  loadingSchema = true
  fieldRows.value = rowsFromSchema(row.schema)
  schemaText.value = JSON.stringify(row.schema || {}, null, 2)
  schemaDirty.value = false
  nextTick(() => { loadingSchema = false })
  drawer.value = true
}
async function save() {
  if (!form.name?.trim()) { ElMessage.warning('请填写模板名称'); return }
  let schema: any
  if (schemaDirty.value) {
    syncFieldsFromSchema()
    try { schema = JSON.parse(schemaText.value) } catch { ElMessage.error('JSON Schema 格式错误'); return }
  } else {
    if (!validateFields()) return
    schema = schemaFromRows()
    schemaText.value = JSON.stringify(schema, null, 2)
  }
  if (!validateFields()) return
  const payload = { ...form, schema }
  if (editing.value && editId.value) {
    await api.put(`/api/templates/${editId.value}`, payload)
    ElMessage.success('模板已保存')
  } else {
    await api.post('/api/templates', payload)
    ElMessage.success('模板已创建')
  }
  drawer.value = false; current.value = null
  await loadCategories()
  await load()
}
async function doPreview() {
  if (!current.value) return
  previewResult.value = await api.post(`/api/templates/${current.value.id}/preview`, { variables: previewVars.value })
}
async function doDownload(url: string) {
  try { await api.download(url); ElMessage.success('下载已开始') }
  catch (e: any) { ElMessage.error(e.message) }
}
async function downloadTemplate(row: any) {
  // 单个模板导出：直接生成 JSON 文本文件下载（浏览器端）
  const blob = new Blob([JSON.stringify(row, null, 2)], { type: 'application/json' })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = `${row.name}.json`
  a.click()
  URL.revokeObjectURL(a.href)
}
async function exportLibrary() {
  try { await api.download('/api/templates/export'); ElMessage.success('导出已开始') }
  catch (e: any) { ElMessage.error(e.message) }
}
function onUploadChange(file: UploadRawFile) { uploadFile.value = file; parseResult.value = null }
async function parseDevice() {
  if (!uploadFile.value) return
  parseResult.value = await api.upload('/api/templates/parse/device-import', uploadFile.value)
}
async function parseChecklist() {
  if (!uploadFile.value) return
  parseResult.value = await api.upload('/api/templates/parse/config-checklist', uploadFile.value)
}
onMounted(async () => { await loadCategories(); await load() })
</script>
