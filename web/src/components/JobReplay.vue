<template>
  <el-dialog v-model="visible" width="1000px" top="4vh"
             :title="`命令下发回放 · 作业 #${jobId}`" class="replay-dialog"
             @closed="stop">
    <div class="replay-toolbar">
      <el-select v-model="activeDevice" placeholder="选择设备" style="width:220px">
        <el-option v-for="d in timeline" :key="d.item_id" :label="d.device_name"
                   :value="d.item_id" />
      </el-select>
      <el-button :icon="isPlaying ? VideoPause : VideoPlay" type="primary"
                 @click="togglePlay">{{ isPlaying ? '暂停' : '播放' }}</el-button>
      <el-button :icon="RefreshLeft" @click="reset">重置</el-button>
      <el-select v-model="speed" style="width:110px">
        <el-option label="0.5x" :value="0.5" /><el-option label="1x" :value="1" />
        <el-option label="2x" :value="2" /><el-option label="4x" :value="4" />
      </el-select>
      <el-slider v-model="cursor" :min="0" :max="maxCursor" style="flex:1;min-width:180px"
                 :show-tooltip="false" @change="onSeek" />
      <span class="replay-progress">{{ cursor }}/{{ maxCursor }}</span>
    </div>

    <div class="replay-hint">
      按交互日志逐条回放命令下发过程：<b>send</b>=下发命令，<b>recv</b>=设备回显，<b>info</b>=连接/状态。
      可拖动进度条跳转到任意时刻。
    </div>

    <div class="replay-stage">
      <div v-for="(lg, i) in visibleLogs" :key="i" class="replay-line" :class="lg.direction">
        <span class="rseq">{{ String(lg.seq).padStart(3, '0') }}</span>
        <span class="rdir">[{{ dirLabel(lg.direction) }}]</span>
        <span class="rcontent">{{ lg.content }}</span>
      </div>
      <div v-if="!visibleLogs.length" class="replay-empty">该设备暂无交互日志</div>
    </div>

    <div v-if="current" class="replay-summary">
      <el-tag :type="current.status === 'success' ? 'success' : 'danger'" effect="plain">
        {{ current.status }}
      </el-tag>
      <span v-if="current.error" class="state-abnormal">{{ current.error }}</span>
      <span class="muted">共 {{ current.commands?.length || 0 }} 条配置命令</span>
    </div>

    <template #footer>
      <el-button @click="visible = false">关闭</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { ref, computed, watch, onUnmounted } from 'vue'
import { VideoPlay, VideoPause, RefreshLeft } from '@element-plus/icons-vue'
import { api } from '../api'

const visible = ref(false)
const jobId = ref(0)
const timeline = ref<any[]>([])
const activeDevice = ref<number | null>(null)
const cursor = ref(0)
const speed = ref(1)
const isPlaying = ref(false)
let timer: number | undefined

const current = computed(() => timeline.value.find((d) => d.item_id === activeDevice.value) || null)
const maxCursor = computed(() => current.value?.logs?.length || 0)
const visibleLogs = computed(() => (current.value?.logs || []).slice(0, cursor.value))

function dirLabel(d: string) { return ({ send: '下发', recv: '回显', info: '信息' } as any)[d] || d }

async function open(job: number) {
  jobId.value = job
  timeline.value = await api.get(`/api/jobs/${job}/timeline`)
  activeDevice.value = timeline.value[0]?.item_id || null
  cursor.value = 0
  isPlaying.value = false
  visible.value = true
  if (maxCursor.value > 0) {
    isPlaying.value = true
    startInner()
  }
}
function stop() { stopTimerOnly(); isPlaying.value = false }
function stopTimerOnly() { if (timer) { clearInterval(timer); timer = undefined } }
function togglePlay() {
  if (isPlaying.value) { stop(); return }
  if (cursor.value >= maxCursor.value) cursor.value = 0
  isPlaying.value = true
  startInner()
}
function startInner() {
  stopTimerOnly()
  timer = window.setInterval(() => {
    cursor.value += 1
    if (cursor.value >= maxCursor.value) {
      cursor.value = maxCursor.value
      stop()
    }
  }, Math.max(120, 600 / speed.value))
}
function reset() { stop(); cursor.value = 0 }
function onSeek() { stop() }

watch(speed, () => { if (isPlaying.value) startInner() })
watch(activeDevice, () => { stop(); cursor.value = 0 })
onUnmounted(() => stop())

defineExpose({ open })
</script>

<style scoped>
.replay-toolbar { display: flex; align-items: center; gap: 10px; margin-bottom: 10px; flex-wrap: wrap; }
.replay-progress { font-size: 12px; color: var(--text-sub); min-width: 56px; text-align: right; }
.replay-hint { font-size: 12px; color: var(--text-sub); margin-bottom: 10px; }
.replay-stage {
  background: #111827; color: #e5e7eb; border-radius: 6px; padding: 12px 16px;
  font-family: Consolas, Monaco, monospace; font-size: 13px; line-height: 1.7;
  height: 52vh; overflow: auto;
}
.replay-line { display: flex; gap: 10px; white-space: pre-wrap; word-break: break-all; margin-bottom: 2px; }
.replay-line.send .rdir { color: #60a5fa; }
.replay-line.recv .rdir { color: #4ade80; }
.replay-line.info .rdir { color: #fbbf24; }
.rseq { color: #64748b; min-width: 28px; text-align: right; user-select: none; }
.rdir { min-width: 48px; }
.rcontent { flex: 1; }
.replay-empty { color: #6b7280; text-align: center; padding: 40px; }
.replay-summary { display: flex; align-items: center; gap: 10px; margin-top: 10px; font-size: 12px; }
</style>
