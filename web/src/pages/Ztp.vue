<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">快速开局</div>
        <div class="page-subtitle">DHCP Option 66/67/43 引导 · 规则匹配 · 配置回连拉取</div>
      </div>
      <div style="display:flex;gap:8px">
        <el-button :icon="QuestionFilled" @click="guideVisible = true">方案说明与限制</el-button>
        <el-button v-if="activeTab === 'rules'" type="primary" @click="ruleVisible = true">新增开局规则</el-button>
      </div>
    </div>

    <!-- 方案说明：开局能不能用、边界在哪，先讲清楚 -->
    <el-alert type="info" :closable="false" show-icon style="margin-bottom:12px">
      <template #title>
        <span>零配开局 = DHCP 引路 → 设备回连 → 平台渲染配置 → <b>人工纳管</b> → 批量下发。平台不主动连接未配置设备，也不会自动把设备加入资产台账；不需要 NETCONF，纳管后走 SSH CLI。</span>
      </template>
    </el-alert>

    <el-tabs v-model="activeTab" type="card" class="ztp-tabs">
      <!-- ========== 规则与回连 ========== -->
      <el-tab-pane label="开局规则与回连" name="rules">
        <el-row :gutter="12">
          <el-col :span="14">
            <div class="page-card" style="padding:16px">
              <div class="section-title">开局规则</div>
              <el-table :data="rules" size="small">
                <el-table-column prop="id" label="#" width="50" />
                <el-table-column prop="name" label="规则名称" width="150" />
                <el-table-column prop="match_type" label="匹配方式" width="130">
                  <template #default="{ row }">{{ matchLabel(row.match_type) }}</template>
                </el-table-column>
                <el-table-column prop="match_value" label="匹配值" min-width="130" />
                <el-table-column prop="template_id" label="模板" width="80">
                  <template #default="{ row }">{{ row.template_id ? '#'+row.template_id : '—' }}</template>
                </el-table-column>
                <el-table-column prop="priority" label="优先级" width="75" />
                <el-table-column label="状态" width="80">
                  <template #default="{ row }"><el-tag size="small" :type="row.enabled ? 'success' : 'info'">{{ row.enabled ? '启用' : '停用' }}</el-tag></template>
                </el-table-column>
                <el-table-column label="操作" width="70">
                  <template #default="{ row }">
                    <el-button link type="danger" size="small" @click="deleteRule(row)">删除</el-button>
                  </template>
                </el-table-column>
              </el-table>
            </div>
          </el-col>
          <el-col :span="10">
            <div class="page-card" style="padding:16px">
              <div class="section-title">手工回连验证</div>
              <div class="select-hint">手工触发设备上电回连，验证规则匹配与配置拉取（不代表设备已真正开局）</div>
              <el-form label-position="top" size="small">
                <el-form-item label="序列号"><el-input v-model="boot.serial" /></el-form-item>
                <el-form-item label="MAC"><el-input v-model="boot.mac" /></el-form-item>
                <el-form-item label="型号"><el-input v-model="boot.model" /></el-form-item>
              </el-form>
              <el-button type="primary" @click="doBootstrap">手工回连验证</el-button>
              <div v-if="bootResult" class="code-block" style="margin-top:12px">{{ JSON.stringify(bootResult, null, 2) }}</div>
              <el-button v-if="bootResult?.data?.config_url" size="small" style="margin-top:8px" @click="previewConfig">预览拉取的配置</el-button>
              <div v-if="configText" class="code-block" style="margin-top:8px">{{ configText }}</div>
            </div>
          </el-col>
        </el-row>
      </el-tab-pane>

      <!-- ========== DHCP 配置 ========== -->
      <el-tab-pane label="DHCP 引导配置" name="dhcp">
        <el-row :gutter="12">
          <el-col :span="10">
            <div class="page-card" style="padding:16px">
              <div class="section-title">网络参数</div>
              <el-form label-position="top" size="small">
                <el-form-item label="平台引导地址（Option 43 / 回连）"><el-input v-model="dhcpForm.platform_url" /></el-form-item>
                <el-form-item label="服务器地址（Option 66）"><el-input v-model="dhcpForm.server_ip" /></el-form-item>
                <el-row :gutter="8">
                  <el-col :span="12"><el-form-item label="网段"><el-input v-model="dhcpForm.subnet" /></el-form-item></el-col>
                  <el-col :span="12"><el-form-item label="掩码"><el-input v-model="dhcpForm.netmask" /></el-form-item></el-col>
                </el-row>
                <el-row :gutter="8">
                  <el-col :span="12"><el-form-item label="网关"><el-input v-model="dhcpForm.gateway" /></el-form-item></el-col>
                  <el-col :span="12"><el-form-item label="DNS"><el-input v-model="dhcpForm.dns" /></el-form-item></el-col>
                </el-row>
                <el-row :gutter="8">
                  <el-col :span="12"><el-form-item label="地址池起"><el-input v-model="dhcpForm.range_start" /></el-form-item></el-col>
                  <el-col :span="12"><el-form-item label="地址池止"><el-input v-model="dhcpForm.range_end" /></el-form-item></el-col>
                </el-row>
                <el-form-item label="引导文件名（Option 67）"><el-input v-model="dhcpForm.bootfile" /></el-form-item>
                <el-form-item label="租约秒数"><el-input-number v-model="dhcpForm.lease_seconds" :min="60" :max="86400" style="width:100%" /></el-form-item>
              </el-form>
              <el-button type="primary" @click="generateDhcp">生成配置</el-button>
              <el-button @click="downloadDhcp">下载</el-button>
            </div>
          </el-col>
          <el-col :span="14">
            <div class="page-card" style="padding:16px">
              <div class="section-title">
                DHCP 服务端配置
                <el-radio-group v-model="dhcpFormat" size="small" style="margin-left:auto">
                  <el-radio-button value="isc">ISC DHCP</el-radio-button>
                  <el-radio-button value="windows">Windows PS</el-radio-button>
                  <el-radio-button value="dnsmasq">dnsmasq</el-radio-button>
                </el-radio-group>
              </div>
              <div class="select-hint">生成后请按现场网卡/网段核对再下发；Windows 脚本需管理员权限运行</div>
              <div class="code-block" style="max-height:520px">{{ dhcpText || '点击左侧「生成配置」' }}</div>
            </div>
          </el-col>
        </el-row>
      </el-tab-pane>

      <!-- ========== 设备侧脚本 ========== -->
      <el-tab-pane label="设备侧引导脚本" name="script">
        <el-row :gutter="12">
          <el-col :span="8">
            <div class="page-card" style="padding:16px">
              <div class="section-title">脚本类型</div>
              <el-form label-position="top" size="small">
                <el-form-item label="目标">
                  <el-select v-model="scriptTarget" style="width:100%">
                    <el-option label="通用 Python（CPE/网关）" value="python" />
                    <el-option label="华为 CLI" value="vrp" />
                    <el-option label="H3C CLI" value="comware" />
                  </el-select>
                </el-form-item>
                <el-form-item label="平台地址"><el-input v-model="dhcpForm.platform_url" /></el-form-item>
                <el-form-item label="引导文件名"><el-input v-model="dhcpForm.bootfile" /></el-form-item>
              </el-form>
              <el-button type="primary" @click="generateScript">生成脚本</el-button>
            </div>
          </el-col>
          <el-col :span="16">
            <div class="page-card" style="padding:16px">
              <div class="section-title">脚本内容 · {{ scriptTarget }}</div>
              <div class="select-hint">设备通过 DHCP Option 67 获取脚本；Python 版会回连平台并拉取启动配置</div>
              <div class="code-block" style="max-height:560px">{{ scriptText || '点击左侧「生成脚本」' }}</div>
            </div>
          </el-col>
        </el-row>
      </el-tab-pane>

      <!-- ========== 引导记录 ========== -->
      <el-tab-pane label="引导记录" name="records">
        <div class="page-card" style="padding:16px">
          <div class="section-title">设备上电回连记录</div>
          <el-table :data="records" size="small">
            <el-table-column prop="id" label="#" width="55" />
            <el-table-column prop="serial" label="序列号" width="140" />
            <el-table-column prop="mac" label="MAC" width="150" />
            <el-table-column prop="model" label="型号" width="150" />
            <el-table-column prop="rule_name" label="匹配规则" min-width="150" />
            <el-table-column prop="status" label="状态" width="100">
              <template #default="{ row }">
                <el-tag size="small" :type="row.status === 'pulled' ? 'success' : row.status === 'matched' ? 'warning' : 'info'">
                  {{ row.status === 'pulled' ? '已拉取配置' : row.status === 'matched' ? '已匹配' : '未匹配' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="client_ip" label="来源 IP" width="120" />
            <el-table-column prop="pulled_at" label="拉取时间" width="150" />
          </el-table>
        </div>
      </el-tab-pane>
    </el-tabs>

    <!-- 方案说明与限制弹窗 -->
    <el-dialog v-model="guideVisible" title="零配开局：方案说明与限制" width="860px" top="4vh">
      <div class="guide-body">
        <div class="section-title">一句话链路</div>
        <p>DHCP 把设备引到平台 → 设备回连上报身份 → 平台按规则渲染配置经 HTTP 交给设备 → <b>运维手工把设备录入资源管理并绑定 SSH 凭证完成纳管</b> → 配置下发批量推送业务配置。</p>

        <div class="section-title" style="margin-top:16px">谁做什么</div>
        <el-table :data="roleRows" size="small" border>
          <el-table-column prop="stage" label="环节" width="200" />
          <el-table-column prop="who" label="执行方" width="160" />
          <el-table-column prop="platform" label="平台是否代劳" />
        </el-table>

        <div class="section-title" style="margin-top:16px">分支与协议支持</div>
        <el-table :data="supportRows" size="small" border>
          <el-table-column prop="device" label="目标设备" width="220" />
          <el-table-column prop="method" label="开局方式" />
          <el-table-column prop="proto" label="必需协议" width="190" />
          <el-table-column prop="nc" label="NETCONF" width="90" />
          <el-table-column prop="level" label="支持度" width="90" />
        </el-table>

        <div class="section-title" style="margin-top:16px">硬性限制（上线前必读）</div>
        <ul class="limit-list">
          <li>开局成功 ≠ 已纳管：不自动写入资产台账，必须手工/Excel 录入设备。</li>
          <li>平台不主动连接未配置设备；开局阶段是"设备回连平台"，纳管后才是平台 SSH 主动连设备。</li>
          <li>DHCP 服务器、文件服务器（HTTP/TFTP/FTP）都需现场自建自维，平台只生成配置文本与脚本。</li>
          <li>内置驱动只覆盖华为 VRP / H3C Comware 与可运行 Python 的通用设备；其他品牌需定制。</li>
          <li>不需要 NETCONF：平台只有 SSH CLI 与 Mock 两种驱动，作业/巡检/备份全走 SSH。</li>
          <li>免登录的 <code>/api/ztp/bootstrap</code> 与令牌端点上线前必须加签名、白名单、限流；联调后监听地址收回 127.0.0.1。</li>
          <li>开局模板默认口令 ztpadmin / Admin@123456 是演示值，生产必须替换。</li>
          <li>令牌当前只记录拉取状态，不校验一次性与过期；Option 43 子选项、引导文件名按机型手册核对。</li>
        </ul>

        <div class="section-title" style="margin-top:16px">详细指南</div>
        <p>完整步骤、参数说明与验收清单见右上角「帮助 → 零配开局指南」，或独立文件 <code>docs/manual/ZTP_GUIDE.md</code>。</p>
      </div>
      <template #footer>
        <el-button type="primary" @click="guideVisible = false">知道了</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="ruleVisible" title="新增开局规则" width="520px">
      <el-form :model="ruleForm" label-position="top" size="small">
        <el-form-item label="规则名称"><el-input v-model="ruleForm.name" /></el-form-item>
        <el-form-item label="匹配方式">
          <el-select v-model="ruleForm.match_type" style="width:100%">
            <el-option label="序列号前缀" value="serial_prefix" /><el-option label="MAC 段" value="mac" />
            <el-option label="型号" value="model" /><el-option label="上联端口" value="port" />
          </el-select>
        </el-form-item>
        <el-form-item label="匹配值"><el-input v-model="ruleForm.match_value" /></el-form-item>
        <el-form-item label="套用模板ID"><el-input-number v-model="ruleForm.template_id" :min="1" style="width:100%" /></el-form-item>
        <el-form-item label="优先级"><el-input-number v-model="ruleForm.priority" :min="1" style="width:100%" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="ruleVisible = false">取消</el-button>
        <el-button type="primary" @click="saveRule">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { QuestionFilled } from '@element-plus/icons-vue'
import { api, getToken } from '../api'

const guideVisible = ref(false)
const roleRows = [
  { stage: '开局模板 / 变量 / 规则', who: '平台模板中心 + ZTP', platform: '是' },
  { stage: '配置渲染、令牌签发', who: '平台 ZTP 模块', platform: '是' },
  { stage: '生成 DHCP / 脚本文本', who: '平台 ZTP 模块', platform: '只生成文本，不部署' },
  { stage: '运行 DHCP、文件服务器', who: '现场服务器', platform: '否' },
  { stage: '执行引导、写启动配置、重启', who: '设备自身', platform: '否' },
  { stage: '设备录入台账（纳管）', who: '运维人员', platform: '否，不自动' },
  { stage: '纳管后批量下发业务配置', who: '配置下发', platform: '是' },
]
const supportRows = [
  { device: '通用 CPE / 网关（可跑 Python 3）', method: 'Python 脚本回连拉配置', proto: 'DHCP + HTTP(S)', nc: '不需要', level: '✅ 完整' },
  { device: '华为交换机/路由器（VRP）', method: '中间文件 / CLI 片段', proto: 'DHCP + TFTP/FTP', nc: '不需要', level: '⚠️ 需自备文件服务' },
  { device: 'H3C 交换机/路由器（Comware）', method: '中间文件 / CLI 片段', proto: 'DHCP + TFTP/FTP', nc: '不需要', level: '⚠️ 需自备文件服务' },
  { device: '其他品牌（锐捷/思科等）', method: '需自写脚本与模板', proto: '视设备而定', nc: '不需要', level: '❌ 不覆盖' },
]
const activeTab = ref('rules')
const rules = ref<any[]>([])
const records = ref<any[]>([])
const ruleVisible = ref(false)
const ruleForm = ref({ name: '', match_type: 'serial_prefix', match_value: '', template_id: 1, priority: 100 })
const boot = ref({ serial: '210235A9', mac: '00:11:22:33:44:55', model: 'S5735-24T4S' })
const bootResult = ref<any>(null)
const configText = ref('')
const dhcpFormat = ref('isc')
const dhcpText = ref('')
const scriptTarget = ref('python')
const scriptText = ref('')
const dhcpForm = ref({
  platform_url: 'http://127.0.0.1:8000', server_ip: '10.0.0.10', subnet: '10.0.0.0',
  netmask: '255.255.255.0', gateway: '10.0.0.1', dns: '10.0.0.2',
  range_start: '10.0.0.100', range_end: '10.0.0.200', bootfile: 'ztp/bootstrap.py', lease_seconds: 600,
})

function matchLabel(t: string) { return ({ serial_prefix:'序列号前缀', mac:'MAC段', model:'型号', port:'上联端口', rack:'机柜位置' } as any)[t] || t }
async function load() { rules.value = await api.get('/api/ztp/rules') }
async function loadRecords() { records.value = await api.get('/api/ztp/bootstraps') }
async function saveRule() {
  if (!ruleForm.value.name) { ElMessage.warning('请填写规则名称'); return }
  await api.post('/api/ztp/rules', ruleForm.value)
  ElMessage.success('规则已创建'); ruleVisible.value = false; load()
}
async function deleteRule(row: any) {
  await ElMessageBox.confirm(`确认删除规则「${row.name}」？`, '提示', { type: 'warning' })
  await api.delete(`/api/ztp/rules/${row.id}`)
  ElMessage.success('规则已删除'); load()
}
async function doBootstrap() {
  bootResult.value = await api.post('/api/ztp/bootstrap', boot.value)
  configText.value = ''
  loadRecords()
}
async function previewConfig() {
  const url = bootResult.value?.data?.config_url
  if (!url) return
  const res = await fetch(url)
  configText.value = await res.text()
}
async function generateDhcp() {
  const res = await api.post('/api/ztp/dhcp/render', { ...dhcpForm.value, format: dhcpFormat.value })
  dhcpText.value = res.content
  ElMessage.success('配置已生成')
}
function downloadDhcp() {
  const q = new URLSearchParams({ ...dhcpForm.value, format: dhcpFormat.value } as any)
  q.set('token', getToken())
  window.location.href = `/api/ztp/dhcp/download?${q.toString()}`
}
async function generateScript() {
  const q = new URLSearchParams({ target: scriptTarget.value, platform_url: dhcpForm.value.platform_url, bootfile: dhcpForm.value.bootfile })
  const res = await api.get(`/api/ztp/dhcp/script?${q.toString()}`)
  scriptText.value = res.content
  ElMessage.success('脚本已生成')
}
onMounted(async () => { await load(); loadRecords() })
</script>

<style scoped>
.ztp-tabs :deep(.el-tabs__header) { margin-bottom: 12px; }
.select-hint { font-size: 12px; color: #6b7280; margin: 4px 0 10px; }
.guide-body { line-height: 1.75; }
.guide-body p { margin: 6px 0; color: var(--text); }
.limit-list { margin: 6px 0; padding-left: 20px; }
.limit-list li { margin: 5px 0; }
.guide-body code { background: var(--bg-soft); border: 1px solid var(--border); border-radius: 3px; padding: 0 4px; }
</style>
