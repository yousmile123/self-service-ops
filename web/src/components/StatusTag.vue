<template>
  <span :class="['badge-state', stateClass]">{{ text }}</span>
</template>

<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ status: string }>()

const map: Record<string, { text: string; cls: string }> = {
  pending: { text: '待执行', cls: 'state-unreachable' },
  dryrun: { text: '已预演', cls: 'state-attention' },
  confirmed: { text: '已确认', cls: 'state-attention' },
  running: { text: '执行中', cls: 'state-attention' },
  backup: { text: '备份中', cls: 'state-attention' },
  success: { text: '成功', cls: 'state-normal' },
  partial: { text: '部分成功', cls: 'state-attention' },
  failed: { text: '失败', cls: 'state-abnormal' },
  aborted: { text: '已中止', cls: 'state-unreachable' },
  skipped: { text: '已跳过', cls: 'state-unreachable' },
  normal: { text: '正常', cls: 'state-normal' },
  attention: { text: '关注', cls: 'state-attention' },
  abnormal: { text: '异常', cls: 'state-abnormal' },
  unreachable: { text: '不可达', cls: 'state-unreachable' },
  online: { text: '在线', cls: 'state-normal' },
  offline: { text: '不可达', cls: 'state-unreachable' },
  error: { text: '连接异常', cls: 'state-abnormal' },
  unknown: { text: '未检测', cls: 'state-unreachable' },
}
const text = computed(() => map[props.status]?.text || props.status)
const stateClass = computed(() => map[props.status]?.cls || '')
</script>
