<script setup lang="ts">
import { apiKey } from '../store'
</script>

<template>
  <h1>Help</h1>
  <section class="card">
    <h2>What the soil values mean</h2>
    <dl class="summary">
      <dt>Soil organic carbon</dt><dd>The share of carbon in your soil, from a soil test. Higher usually means healthier soil.</dd>
      <dt>Bulk density</dt><dd>How compact the soil is. Use 1.3 if it was not measured.</dd>
      <dt>Soil pH</dt><dd>Below 7 is acid, above 7 is alkaline.</dd>
    </dl>
  </section>
  <section class="card">
    <h2>Plan statuses</h2>
    <dl class="summary">
      <dt>Waiting for approval</dt><dd>You need to approve or reject the plan.</dd>
      <dt>Complete</dt><dd>The plan is finished.</dd>
      <dt>Rejected</dt><dd>You turned the plan down.</dd>
      <dt>Needs attention</dt><dd>The system could not finish on its own. The plan page says why.</dd>
    </dl>
  </section>
  <section class="card">
    <h2>API key</h2>
    <label>Only needed if your server requires one. It is kept until you close this tab.
      <input v-model="apiKey" type="password" autocomplete="off" />
    </label>
  </section>
  <p class="muted">Suggestions are for planning discussions. Check them with an agronomist before acting.</p>
</template>
