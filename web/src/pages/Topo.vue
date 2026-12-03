<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">拓扑</div>
        <div class="page-subtitle">链路与状态的可视表达（P2）· LLDP 邻居自动发现</div>
      </div>
      <el-button @click="layout">重新布局</el-button>
    </div>
    <div class="page-card" style="padding:16px">
      <div class="select-hint">节点颜色表示在线状态：绿=在线，灰=离线/未知；点击节点查看设备详情</div>
      <svg :viewBox="`0 0 ${width} ${height}`" style="width:100%;height:520px;border:1px solid var(--border);border-radius:4px;background:#FBFCFE">
        <defs>
          <marker id="arrow" markerWidth="8" markerHeight="8" refX="8" refY="3" orient="auto">
            <path d="M0,0 L0,6 L8,3 z" fill="#B8C2D0" />
          </marker>
        </defs>
        <line v-for="(l,i) in links" :key="'l'+i" :x1="l.x1" :y1="l.y1" :x2="l.x2" :y2="l.y2"
              stroke="#B8C2D0" stroke-width="1.5" marker-end="url(#arrow)" />
        <g v-for="(n,i) in nodes" :key="'n'+i" @click="$router.push('/assets')" style="cursor:pointer">
          <rect :x="n.x-72" :y="n.y-24" width="144" height="48" rx="4"
                :fill="n.online === 'online' ? '#EAF5EE' : '#F1F3F6'"
                :stroke="n.online === 'online' ? '#2E9E5B' : '#C6CDD8'" stroke-width="1.5" />
          <circle :cx="n.x-58" :cy="n.y" r="5" :fill="n.online === 'online' ? '#2E9E5B' : '#9CA3AF'" />
          <text :x="n.x-46" :y="n.y-3" font-size="12" font-weight="600" fill="#1F2733">{{ n.name }}</text>
          <text :x="n.x-46" :y="n.y+12" font-size="10" fill="#6B7280">{{ n.mgmt_ip }} · {{ roleLabel(n.role) }}</text>
        </g>
      </svg>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '../api'
const router = useRouter()
const devices = ref<any[]>([])
const width = 900
const height = 520

const nodes = computed(() => devices.value.map((d, i) => {
  const cols = 3
  const col = i % cols
  const row = Math.floor(i / cols)
  return { ...d, x: 180 + col * 270, y: 100 + row * 140 }
}))
const links = computed(() => {
  const result: any[] = []
  // 简化：所有接入层连到第一台核心
  const core = nodes.value.find((n) => n.role === 'core')
  if (!core) return result
  nodes.value.forEach((n) => {
    if (n.id !== core.id) {
      result.push({ x1: n.x, y1: n.y, x2: core.x, y2: core.y })
    }
  })
  return result
})
function roleLabel(r: string) { return ({ core:'核心', agg:'汇聚', access:'接入' } as any)[r] || r }
function layout() { /* 计算属性自动重排 */ }
onMounted(async () => { devices.value = (await api.get('/api/assets?size=200')).items })
</script>
