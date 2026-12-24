<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { getHealth } from './api'
import { creation } from './store'

const offline = ref<string[]>([])
const serviceNames: Record<string, string> = { neo4j_http: 'knowledge graph', qdrant: 'document search', ollama: 'language model' }

onMounted(async () => {
  try {
    const health = await getHealth()
    offline.value = Object.keys(health).filter((key) => !health[key]).map((key) => serviceNames[key] ?? key)
  } catch {
    offline.value = ['server']
  }
})
</script>

<template>
  <header class="topbar">
    <RouterLink to="/" class="brand">SoilGraph</RouterLink>
    <nav>
      <RouterLink to="/">Home</RouterLink>
      <RouterLink to="/new">New plan</RouterLink>
      <RouterLink to="/plans">My plans</RouterLink>
      <RouterLink to="/help">Help</RouterLink>
    </nav>
  </header>
  <p v-if="offline.length" class="banner" role="alert">Not available right now: {{ offline.join(', ') }}. New plans may fail.</p>
  <p v-if="creation.busy" class="banner"><RouterLink to="/new">Your plan is being prepared ({{ creation.seconds }}s)</RouterLink></p>
  <main>
    <RouterView :key="$route.path" />
  </main>
  <footer>Prototype for planning discussions. Carbon values are illustrative and not certified.</footer>
</template>
