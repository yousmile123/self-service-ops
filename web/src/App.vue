<template>
  <router-view />
</template>

<script setup lang="ts">
import { onMounted } from 'vue'
import { useAppStore } from './store'

const store = useAppStore()
onMounted(() => store.bootstrap())
</script>
