<template>
  <div class="topo-page">
    <div class="page-head">
      <div>
        <div class="page-title">网络拓扑</div>
        <div class="page-subtitle">LLDP 邻居自动发现 · 可拖动布局 · 链路与状态可视化</div>
      </div>
      <div class="head-actions">
        <el-input v-model="keyword" placeholder="搜索设备名 / IP" clearable size="default"
                  class="topo-search" :prefix-icon="Search" />
        <el-button :icon="Refresh" :loading="loading" @click="loadGraph">刷新</el-button>
        <el-button type="primary" :icon="Connection" :loading="collecting" @click="collectAll">
          LLDP 采集
        </el-button>
      </div>
    </div>

    <div class="stat-row">
      <div class="stat-item"><span class="stat-num">{{ graph.stats.devices }}</span><span class="stat-label">设备</span></div>
      <div class="stat-item"><span class="stat-num">{{ graph.stats.managed }}</span><span class="stat-label">已纳管</span></div>
      <div class="stat-item"><span class="stat-num">{{ graph.stats.links }}</span><span class="stat-label">链路</span></div>
      <div class="stat-item"><span class="stat-num">{{ graph.stats.lldp_links }}</span><span class="stat-label">LLDP 发现</span></div>
      <div class="stat-item"><span class="stat-num">{{ graph.stats.manual_links }}</span><span class="stat-label">手工录入</span></div>
      <div class="stat-tip">节点可拖动；鼠标滚轮缩放，空白处拖动平移</div>
    </div>

    <div class="topo-card">
      <svg ref="svgRef" class="topo-svg" :viewBox="`0 0 ${VIEW_W} ${VIEW_H}`"
           @pointerdown="onBgDown" @wheel.prevent="onWheel">
        <defs>
          <marker id="topo-arrow" markerWidth="9" markerHeight="9" refX="9" refY="3" orient="auto">
            <path d="M0,0 L0,6 L9,3 z" :fill="arrowColor" />
          </marker>
          <pattern id="topo-grid" width="40" height="40" patternUnits="userSpaceOnUse">
            <path d="M 40 0 L 0 0 0 40" fill="none" :stroke="gridColor" stroke-width="0.6" />
          </pattern>
        </defs>

        <rect :x="0" :y="0" :width="VIEW_W" :height="VIEW_H" fill="url(#topo-grid)" />

        <g :transform="`translate(${pan.x},${pan.y}) scale(${zoom})`">
          <!-- 链路 -->
          <g v-for="l in drawnLinks" :key="'l' + l.id">
            <line :x1="l.x1" :y1="l.y1" :x2="l.x2" :y2="l.y2"
                  :stroke="l.color" :stroke-width="l.highlight ? 2.6 : 1.6"
                  :stroke-dasharray="l.dashed ? '6 4' : ''"
                  :marker-end="`url(#topo-arrow)`" opacity="0.85" />
            <text :x="(l.x1 + l.x2) / 2" :y="(l.y1 + l.y2) / 2 - 6" text-anchor="middle"
                  font-size="10" :fill="mutedColor">{{ l.label }}</text>
          </g>

          <!-- 真实节点 -->
          <g v-for="n in visibleNodes" :key="'n' + n.id" class="topo-node"
             :transform="`translate(${pos[n.id].x},${pos[n.id].y})`"
             @pointerdown.stop="onNodeDown($event, n)" @click.stop="onNodeClick(n)">
            <rect :x="-70" :y="-25" width="140" height="50" rx="6"
                  :fill="nodeFill" :stroke="selected && selected.id === n.id ? accent : nodeStroke"
                  :stroke-width="selected && selected.id === n.id ? 2.4 : 1.4" />
            <circle :cx="-55" :cy="0" r="5.5" :fill="statusColor(n.online)" />
            <text :x="-42" :y="-4" font-size="12.5" font-weight="600" :fill="textColor">{{ n.name }}</text>
            <text :x="-42" :y="12" font-size="10" :fill="mutedColor">{{ n.mgmt_ip }} · {{ roleLabel(n.role) }}</text>
          </g>

          <!-- 未匹配邻居的虚拟节点 -->
          <g v-for="g in ghostNodes" :key="'g' + g.key" class="topo-node ghost"
             :transform="`translate(${g.x},${g.y})`">
            <rect :x="-70" :y="-22" width="140" height="44" rx="6"
                  :fill="ghostFill" :stroke="ghostStroke" stroke-width="1.2" stroke-dasharray="5 3" />
            <text :x="0" :y="-2" text-anchor="middle" font-size="11.5" :fill="mutedColor">{{ g.name }}</text>
            <text :x="0" :y="13" text-anchor="middle" font-size="9.5" :fill="mutedColor">未匹配资产</text>
          </g>
        </g>
      </svg>

      <!-- 悬浮工具栏 -->
      <div class="topo-tools">
        <el-button-group>
          <el-button size="small" :icon="ZoomIn" title="放大" @click="zoomBy(1.2)" />
          <el-button size="small" :icon="ZoomOut" title="缩小" @click="zoomBy(1 / 1.2)" />
          <el-button size="small" :icon="FullScreen" title="适应画布" @click="fitView" />
        </el-button-group>
        <el-button-group>
          <el-button size="small" :icon="Rank" title="自动布局" @click="autoLayout" />
          <el-button size="small" :icon="Plus" title="手工添加链路" @click="linkVisible = true" />
          <el-dropdown trigger="click" @command="onClearCommand">
            <el-button size="small" :icon="Delete" title="清除链路" />
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="lldp">清除 LLDP 链路</el-dropdown-item>
                <el-dropdown-item command="manual">清除手工链路</el-dropdown-item>
                <el-dropdown-item command="all" divided>清除全部链路</el-dropdown-item>
                <el-dropdown-item command="positions">恢复自动布局</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </el-button-group>
      </div>

      <div class="topo-legend">
        <span><i class="dot ok"></i>在线</span>
        <span><i class="dot off"></i>离线/未知</span>
        <span><i class="line solid"></i>已匹配链路</span>
        <span><i class="line dashed"></i>未匹配邻居</span>
      </div>
      <div v-if="!graph.nodes.length" class="topo-empty">暂无设备，请先在「资源管理」添加设备</div>
      <div v-if="saving" class="save-hint">布局保存中…</div>
    </div>

    <!-- 节点详情 -->
    <el-drawer v-model="detailVisible" :title="selected ? selected.name : '设备详情'" size="420px">
      <template v-if="selected">
        <el-descriptions :column="1" border size="small">
          <el-descriptions-item label="名称">{{ selected.name }}</el-descriptions-item>
          <el-descriptions-item label="管理 IP">{{ selected.mgmt_ip }}</el-descriptions-item>
          <el-descriptions-item label="角色">{{ roleLabel(selected.role) }}</el-descriptions-item>
          <el-descriptions-item label="厂商">{{ selected.vendor }}</el-descriptions-item>
          <el-descriptions-item label="型号">{{ selected.model || '—' }}</el-descriptions-item>
          <el-descriptions-item label="状态">
            <el-tag :type="selected.online === 'online' ? 'success' : 'info'" size="small">
              {{ selected.online === 'online' ? '在线' : '离线/未知' }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="纳管">
            {{ selected.managed ? '已纳管（可下发作业）' : '未纳管（需绑定 SSH 凭证）' }}
          </el-descriptions-item>
        </el-descriptions>

        <div class="drawer-section">
          <div class="section-title">
            链路（{{ nodeLinks.length }}）
            <el-button size="small" type="primary" link :loading="collecting"
                       @click="collectOne(selected)">采集此设备 LLDP</el-button>
          </div>
          <div v-if="!nodeLinks.length" class="empty-hint">暂无链路，点「采集此设备 LLDP」发现邻居</div>
          <div v-for="l in nodeLinks" :key="l.id" class="link-row">
            <div class="link-main">
              <span class="link-port">{{ l.direction === 'out' ? l.local_port : l.peer_port }}</span>
              <span class="link-arrow">→</span>
              <span class="link-peer">{{ l.direction === 'out' ? l.peer_name : l.peer_name }}</span>
              <el-tag size="small" :type="l.source === 'lldp' ? 'success' : 'warning'" effect="plain">
                {{ l.source === 'lldp' ? 'LLDP' : '手工' }}
              </el-tag>
            </div>
            <el-button size="small" type="danger" link :icon="Delete" @click="removeLink(l.id)" />
          </div>
        </div>

        <div class="drawer-actions">
          <el-button type="primary" @click="$router.push('/assets')">查看设备台账</el-button>
          <el-button @click="$router.push('/deploy')">下发配置作业</el-button>
        </div>
      </template>
    </el-drawer>

    <!-- 手工添加链路 -->
    <el-dialog v-model="linkVisible" title="手工添加链路" width="480px">
      <el-form :model="linkForm" label-width="100px" size="default">
        <el-form-item label="本端设备" required>
          <el-select v-model="linkForm.local_device_id" filterable placeholder="选择设备" style="width:100%">
            <el-option v-for="d in graph.nodes" :key="d.id" :label="`${d.name} (${d.mgmt_ip})`" :value="d.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="本端端口"><el-input v-model="linkForm.local_port" placeholder="如 GE0/0/1" /></el-form-item>
        <el-form-item label="对端设备">
          <el-select v-model="linkForm.peer_device_id" filterable clearable placeholder="可留空，用下方名称" style="width:100%">
            <el-option v-for="d in graph.nodes" :key="d.id" :label="`${d.name} (${d.mgmt_ip})`" :value="d.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="对端名称"><el-input v-model="linkForm.peer_name" placeholder="未选设备时填写" /></el-form-item>
        <el-form-item label="对端端口"><el-input v-model="linkForm.peer_port" placeholder="如 GE0/0/24" /></el-form-item>
        <el-form-item label="链路状态">
          <el-select v-model="linkForm.status" style="width:100%">
            <el-option label="正常" value="up" />
            <el-option label="断开" value="down" />
            <el-option label="未知" value="unknown" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="linkVisible = false">取消</el-button>
        <el-button type="primary" :loading="savingLink" @click="submitLink">确定</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, onMounted, onBeforeUnmount } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  Search, Refresh, Connection, ZoomIn, ZoomOut, FullScreen, Rank, Plus, Delete,
} from '@element-plus/icons-vue'
import { api } from '../api'

const VIEW_W = 1600
const VIEW_H = 1000
const NODE_W = 140
const NODE_H = 50

const graph = reactive<{ nodes: any[]; links: any[]; stats: any }>({
  nodes: [], links: [], stats: { devices: 0, managed: 0, links: 0, lldp_links: 0, manual_links: 0 },
})
const pos = reactive<Record<number, { x: number; y: number }>>({})
const keyword = ref('')
const loading = ref(false)
const collecting = ref(false)
const saving = ref(false)
const savingLink = ref(false)
const zoom = ref(1)
const pan = reactive({ x: 0, y: 0 })
const selected = ref<any>(null)
const detailVisible = ref(false)
const linkVisible = ref(false)
const svgRef = ref<SVGSVGElement | null>(null)

const linkForm = reactive({
  local_device_id: null as number | null, local_port: '', peer_device_id: null as number | null,
  peer_name: '', peer_port: '', status: 'up',
})

// 主题色（跟随平台 CSS 变量，SVG 里用 getComputedStyle 取）
const cssVar = (name: string, fallback: string) => {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim()
  return v || fallback
}
const accent = computed(() => cssVar('--primary', '#1668DC'))
const arrowColor = computed(() => cssVar('--border', '#B8C2D0'))
const gridColor = computed(() => cssVar('--border', '#E5EAF0'))
const textColor = computed(() => cssVar('--text', '#1F2733'))
const mutedColor = computed(() => cssVar('--text-sub', '#6B7280'))
const nodeStroke = computed(() => cssVar('--border', '#C6CDD8'))
const nodeFill = computed(() => cssVar('--card-bg', '#FFFFFF'))
const ghostFill = computed(() => cssVar('--bg-soft', '#F1F3F6'))
const ghostStroke = computed(() => cssVar('--border', '#C6CDD8'))

const visibleNodes = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  if (!kw) return graph.nodes
  return graph.nodes.filter((n: any) =>
    n.name.toLowerCase().includes(kw) || n.mgmt_ip.includes(kw))
})

const statusColor = (s: string) => s === 'online' ? '#2E9E5B' : '#9CA3AF'
const roleLabel = (r: string) =>
  ({ core: '核心', agg: '汇聚', access: '接入', security: '安全' } as any)[r] || r

function ensurePos() {
  // 未保存坐标的设备按角色分层自动排布
  const order: Record<string, number> = { core: 0, agg: 1, access: 2, security: 3 }
  const sorted = [...graph.nodes].sort((a: any, b: any) =>
    (order[a.role] ?? 9) - (order[b.role] ?? 9) || a.id - b.id)
  const layers: Record<number, any[]> = {}
  sorted.forEach((n: any) => {
    const lv = order[n.role] ?? 3
    ;(layers[lv] ||= []).push(n)
  })
  Object.keys(layers).forEach((lv) => {
    const row = layers[Number(lv)]
    const gap = Math.min(240, (VIEW_W - 200) / Math.max(row.length, 1))
    const totalW = gap * (row.length - 1)
    row.forEach((n: any, i: number) => {
      if (pos[n.id] == null) {
        pos[n.id] = { x: VIEW_W / 2 - totalW / 2 + i * gap, y: 130 + Number(lv) * 200 }
      }
    })
  })
}

const nodeById = computed(() => {
  const m: Record<number, any> = {}
  graph.nodes.forEach((n: any) => { m[n.id] = n })
  return m
})

// 未匹配资产的邻居 → 虚拟节点，围绕其本端设备摆放
const ghostNodes = computed(() => {
  const ghosts: Record<string, { key: string; name: string; anchor: number }> = {}
  graph.links.forEach((l: any) => {
    if (!l.peer_device_id && l.peer_name) {
      const key = `${l.local_device_id}|${l.peer_name}`
      if (!ghosts[key]) ghosts[key] = { key, name: l.peer_name, anchor: l.local_device_id }
    }
  })
  return Object.values(ghosts).map((g, i) => {
    const a = pos[g.anchor] || { x: VIEW_W / 2, y: VIEW_H / 2 }
    return { ...g, x: Math.min(VIEW_W - 90, a.x + 150), y: Math.min(VIEW_H - 40, a.y + 55 + (i % 3) * 40) }
  })
})

const drawnLinks = computed(() => {
  const result: any[] = []
  graph.links.forEach((l: any) => {
    const from = pos[l.local_device_id]
    let to = l.peer_device_id ? pos[l.peer_device_id] : null
    let dashed = false
    if (!to) {
      const g = ghostNodes.value.find((x: any) =>
        x.name === l.peer_name && x.anchor === l.local_device_id)
      if (g) { to = { x: g.x, y: g.y }; dashed = true }
    }
    if (!from || !to) return
    const dx = to.x - from.x
    const dy = to.y - from.y
    const len = Math.sqrt(dx * dx + dy * dy) || 1
    const startX = from.x + (dx / len) * (NODE_W / 2)
    const startY = from.y + (dy / len) * (NODE_H / 2)
    const endX = to.x - (dx / len) * (NODE_W / 2 + 10)
    const endY = to.y - (dy / len) * (NODE_H / 2 + 10)
    const highlight = selected.value &&
      (selected.value.id === l.local_device_id || selected.value.id === l.peer_device_id)
    result.push({
      id: l.id, x1: startX, y1: startY, x2: endX, y2: endY,
      color: l.status === 'down' ? '#E05252' : dashed ? '#9CA3AF' : accent.value,
      dashed: dashed || l.status !== 'up',
      highlight,
      label: [l.local_port, l.peer_port].filter(Boolean).join(' ↔ '),
    })
  })
  return result
})

const nodeLinks = computed(() => {
  if (!selected.value) return []
  const id = selected.value.id
  return graph.links
    .filter((l: any) => l.local_device_id === id || l.peer_device_id === id)
    .map((l: any) => ({ ...l, direction: l.local_device_id === id ? 'out' : 'in' }))
})

async function loadGraph() {
  loading.value = true
  try {
    const res: any = await api.get('/api/topo/graph')
    graph.nodes = res.nodes || []
    graph.links = res.links || []
    graph.stats = res.stats || graph.stats
    // 清理已删除设备的坐标
    const ids = new Set(graph.nodes.map((n: any) => n.id))
    Object.keys(pos).forEach((k) => { if (!ids.has(Number(k))) delete pos[Number(k)] })
    graph.nodes.forEach((n: any) => {
      if (n.x != null && n.y != null) pos[n.id] = { x: n.x, y: n.y }
    })
    ensurePos()
  } catch (e: any) {
    ElMessage.error(e?.message || '加载拓扑失败')
  } finally {
    loading.value = false
  }
}

/** 采集已改为后台执行：提交后轮询图谱，链路数量变化即认为采完。 */
async function pollGraph(beforeLldp: number, tries = 10) {
  for (let i = 0; i < tries; i++) {
    await new Promise((r) => setTimeout(r, 1500))
    await loadGraph()
    const now = graph.links.filter((l: any) => l.source === 'lldp').length
    if (now !== beforeLldp) return
  }
}

async function collectAll() {
  collecting.value = true
  try {
    const before = graph.links.filter((l: any) => l.source === 'lldp').length
    const res: any = await api.post('/api/topo/collect', { device_ids: [] })
    const n = res?.submitted ?? 0
    if (!n) { ElMessage.warning('没有可采集的设备：请先在资源管理绑定 SSH 凭证'); return }
    ElMessage.success(`已提交 ${n} 台设备的 LLDP 采集，正在后台执行…`)
    await pollGraph(before)
    ElMessage.success('LLDP 采集已完成，图谱已刷新')
  } catch (e: any) {
    ElMessage.error(e?.message || 'LLDP 采集失败')
  } finally {
    collecting.value = false
  }
}

async function collectOne(n: any) {
  collecting.value = true
  try {
    const before = graph.links.filter((l: any) => l.source === 'lldp' && l.local_device_id === n.id).length
    await api.post('/api/topo/collect', { device_ids: [n.id] })
    ElMessage.success(`已提交 ${n.name} 的 LLDP 采集`)
    await pollGraph(before)
    const fresh = graph.nodes.find((x: any) => x.id === n.id)
    if (fresh) selected.value = fresh
  } catch (e: any) {
    ElMessage.error(e?.message || '采集失败')
  } finally {
    collecting.value = false
  }
}

function onNodeClick(n: any) {
  if (dragMoved) return
  selected.value = n
  detailVisible.value = true
}

// ---- 拖动 / 平移 / 缩放 ----
let drag: { id: number; sx: number; sy: number; ox: number; oy: number } | null = null
let panning: { sx: number; sy: number; ox: number; oy: number } | null = null
let dragMoved = false

function toGraphPoint(e: PointerEvent) {
  const rect = svgRef.value!.getBoundingClientRect()
  const scaleX = VIEW_W / rect.width
  const scaleY = VIEW_H / rect.height
  return { x: (e.clientX - rect.left) * scaleX, y: (e.clientY - rect.top) * scaleY }
}

function onNodeDown(e: PointerEvent, n: any) {
  const p = toGraphPoint(e)
  drag = { id: n.id, sx: p.x, sy: p.y, ox: pos[n.id].x, oy: pos[n.id].y }
  dragMoved = false
}
function onBgDown(e: PointerEvent) {
  const p = toGraphPoint(e)
  panning = { sx: p.x, sy: p.y, ox: pan.x, oy: pan.y }
  dragMoved = false
}
function onPointerMove(e: PointerEvent) {
  const p = toGraphPoint(e)
  if (drag) {
    const dx = (p.x - drag.sx) / zoom.value
    const dy = (p.y - drag.sy) / zoom.value
    if (Math.abs(dx) + Math.abs(dy) > 2) dragMoved = true
    pos[drag.id] = { x: drag.ox + dx, y: drag.oy + dy }
  } else if (panning) {
    pan.x = panning.ox + (p.x - panning.sx)
    pan.y = panning.oy + (p.y - panning.sy)
  }
}
let saveTimer: any = null
function onPointerUp() {
  if (drag) {
    drag = null
    // 拖动结束自动保存，防抖避免频繁写库
    clearTimeout(saveTimer)
    saveTimer = setTimeout(() => { void savePositions() }, 400)
  }
  panning = null
  setTimeout(() => { dragMoved = false }, 0)
}
function onWheel(e: WheelEvent) {
  const factor = e.deltaY < 0 ? 1.1 : 1 / 1.1
  zoomBy(factor)
}
function zoomBy(factor: number) {
  zoom.value = Math.min(3, Math.max(0.4, zoom.value * factor))
}
function fitView() {
  zoom.value = 1
  pan.x = 0
  pan.y = 0
}
function autoLayout() {
  Object.keys(pos).forEach((k) => delete pos[Number(k)])
  ensurePos()
  fitView()
  void savePositions(true)
}
async function savePositions(force = false) {
  if (!force && !Object.keys(pos).length) return
  saving.value = true
  try {
    const items = graph.nodes
      .filter((n: any) => pos[n.id] != null)
      .map((n: any) => ({ device_id: n.id, x: pos[n.id].x, y: pos[n.id].y }))
    await api.put('/api/topo/positions', { items })
  } catch {
    // 静默失败，不打断拖动体验
  } finally {
    saving.value = false
  }
}

async function onClearCommand(cmd: string) {
  try {
    if (cmd === 'positions') {
      await api.post('/api/topo/positions/reset')
      autoLayout()
      ElMessage.success('已恢复自动布局')
      return
    }
    await ElMessageBox.confirm(
      `确定清除${cmd === 'all' ? '全部' : cmd === 'lldp' ? ' LLDP ' : '手工'}链路吗？`,
      '提示', { type: 'warning' })
    const q = cmd === 'all' ? '' : `?source=${cmd}`
    await api.delete(`/api/topo/links${q}`)
    ElMessage.success('已清除')
    await loadGraph()
  } catch (e: any) {
    if (e !== 'cancel' && e?.message) ElMessage.error(e.message)
  }
}

async function submitLink() {
  if (!linkForm.local_device_id) { ElMessage.warning('请选择本端设备'); return }
  savingLink.value = true
  try {
    await api.post('/api/topo/links', {
      ...linkForm,
      peer_name: linkForm.peer_device_id
        ? (nodeById.value[linkForm.peer_device_id]?.name || '') : linkForm.peer_name,
    })
    ElMessage.success('链路已添加')
    linkVisible.value = false
    await loadGraph()
  } catch (e: any) {
    ElMessage.error(e?.message || '添加失败')
  } finally {
    savingLink.value = false
  }
}

async function removeLink(id: number) {
  try {
    await ElMessageBox.confirm('确定删除这条链路吗？', '提示', { type: 'warning' })
    await api.delete(`/api/topo/links/${id}`)
    ElMessage.success('已删除')
    await loadGraph()
  } catch (e: any) {
    if (e !== 'cancel' && e?.message) ElMessage.error(e.message)
  }
}

onMounted(() => {
  window.addEventListener('pointermove', onPointerMove)
  window.addEventListener('pointerup', onPointerUp)
  void loadGraph()
})
onBeforeUnmount(() => {
  window.removeEventListener('pointermove', onPointerMove)
  window.removeEventListener('pointerup', onPointerUp)
  clearTimeout(saveTimer)
})
</script>

<style scoped>
.topo-page { display: flex; flex-direction: column; gap: 12px; }
.head-actions { display: flex; gap: 8px; align-items: center; }
.topo-search { width: 220px; }
.stat-row { display: flex; gap: 20px; align-items: center; background: var(--card-bg); border: 1px solid var(--border); border-radius: 6px; padding: 10px 16px; }
.stat-item { display: flex; flex-direction: column; align-items: center; min-width: 56px; }
.stat-num { font-size: 18px; font-weight: 700; color: var(--primary); }
.stat-label { font-size: 11px; color: var(--text-sub); margin-top: 2px; }
.stat-tip { margin-left: auto; font-size: 12px; color: var(--text-sub); }
.topo-card { position: relative; background: var(--card-bg); border: 1px solid var(--border); border-radius: 6px; overflow: hidden; }
.topo-svg { width: 100%; height: calc(100vh - 260px); min-height: 460px; display: block; touch-action: none; }
.topo-node { cursor: grab; }
.topo-node:active { cursor: grabbing; }
.topo-tools { position: absolute; top: 12px; right: 12px; display: flex; gap: 8px; }
.topo-legend { position: absolute; bottom: 12px; left: 12px; display: flex; gap: 16px; font-size: 11px; color: var(--text-sub); background: var(--card-bg); padding: 6px 10px; border: 1px solid var(--border); border-radius: 4px; }
.topo-legend span { display: inline-flex; align-items: center; gap: 5px; }
.dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
.dot.ok { background: #2E9E5B; }
.dot.off { background: #9CA3AF; }
.line { width: 18px; height: 0; border-top: 2px solid var(--primary); display: inline-block; }
.line.dashed { border-top-style: dashed; border-color: #9CA3AF; }
.topo-empty { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; color: var(--text-sub); font-size: 14px; pointer-events: none; }
.save-hint { position: absolute; bottom: 12px; right: 12px; font-size: 11px; color: var(--text-sub); }
.drawer-section { margin-top: 20px; }
.section-title { display: flex; justify-content: space-between; align-items: center; font-size: 14px; font-weight: 600; margin-bottom: 10px; }
.empty-hint { font-size: 12px; color: var(--text-sub); padding: 12px 0; }
.link-row { display: flex; justify-content: space-between; align-items: center; padding: 8px 0; border-bottom: 1px solid var(--border); }
.link-main { display: flex; align-items: center; gap: 8px; font-size: 12px; }
.link-port { color: var(--text-sub); }
.link-arrow { color: var(--primary); }
.link-peer { font-weight: 600; }
.drawer-actions { margin-top: 24px; display: flex; gap: 8px; }
</style>
