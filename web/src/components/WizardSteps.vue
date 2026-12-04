<template>
  <!-- 紧凑步骤条：宽度由内容决定，不拉满整行；已完成步骤可点击回退 -->
  <div class="wz-steps">
    <template v-for="(s, i) in steps" :key="i">
      <div class="wz-item"
           :class="{ active: i === active, done: i < active, clickable: i < active }"
           @click="i < active && emit('jump', i)">
        <span class="wz-no">
          <el-icon v-if="i < active" :size="12"><Check /></el-icon>
          <template v-else>{{ i + 1 }}</template>
        </span>
        <span class="wz-text">
          <span class="wz-title">{{ s.title }}</span>
          <span v-if="s.description" class="wz-desc">{{ s.description }}</span>
        </span>
      </div>
      <span v-if="i < steps.length - 1" class="wz-sep" />
    </template>
  </div>
</template>

<script setup lang="ts">
import { Check } from '@element-plus/icons-vue'

defineProps<{
  steps: { title: string; description?: string }[]
  active: number
}>()

const emit = defineEmits<{ (e: 'jump', index: number): void }>()
</script>

<style scoped>
.wz-steps {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 2px;
  margin: 0 0 16px;
  padding-bottom: 14px;
  border-bottom: 1px solid var(--border);
}
.wz-item {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 4px 9px;
  border-radius: 8px;
  transition: background .15s;
}
.wz-item.clickable { cursor: pointer; }
.wz-item.clickable:hover { background: var(--card-bg); }
.wz-item.active { background: rgba(37, 99, 235, .07); }
.wz-no {
  width: 20px; height: 20px;
  border-radius: 50%;
  display: flex; align-items: center; justify-content: center;
  font-size: 12px; font-weight: 600;
  background: var(--border);
  color: var(--text-sub);
  flex: none;
}
.wz-item.active .wz-no { background: var(--primary); color: #fff; }
.wz-item.done .wz-no { background: var(--normal); color: #fff; }
.wz-text { display: flex; flex-direction: column; line-height: 1.35; }
.wz-title { font-size: 12.5px; font-weight: 600; color: var(--text-sub); white-space: nowrap; }
.wz-item.active .wz-title { color: var(--text); }
.wz-item.done .wz-title { color: var(--text); }
.wz-desc { font-size: 11px; color: var(--text-sub); white-space: nowrap; }
.wz-item.active .wz-desc { color: var(--primary); }
.wz-sep { width: 22px; height: 1px; background: var(--border); flex: none; }
</style>
