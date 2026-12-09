<script setup>
import { money, number } from '../utils/format.js'
defineProps({ snapshot: { type: Object, required: true } })

const costLabels = {
  late_penalty: 'Late penalties', overtime: 'Overtime', expedite: 'Expedite premium',
  holding: 'Inventory holding', waste: 'Cancelled-order waste', obsolete: 'Obsolete stock',
}
</script>

<template>
  <section class="panel table-panel">
    <div class="section-heading">
      <div><h2>Scenario score</h2>
        <p>{{ snapshot.report.kpi.orders_done }} completed · {{ snapshot.report.kpi.shortage_events }} execution shortages</p>
      </div>
    </div>
    <div class="table-scroll">
      <table>
        <thead><tr><th>Cost</th><th>Amount</th></tr></thead>
        <tbody><tr v-for="(value, key) in snapshot.report.cost" :key="key"><td>{{ costLabels[key] || key }}</td><td>{{ money(value) }}</td></tr></tbody>
      </table>
    </div>
  </section>
  <section class="panel table-panel">
    <div class="section-heading"><div><h2>Model trace</h2><p>{{ snapshot.ai_enabled ? 'AI configured' : 'Rules active' }} · Replan target {{ number(snapshot.target_ms) }} ms</p></div></div>
    <div v-if="snapshot.ai_trace.length" class="table-scroll">
      <table>
        <thead><tr><th>Prompt</th><th>Model</th><th>Status</th><th>Input tokens</th><th>Output tokens</th><th>Time</th></tr></thead>
        <tbody>
          <tr v-for="(trace, index) in snapshot.ai_trace" :key="index">
            <td>{{ trace.version }}</td><td>{{ trace.model }}</td><td>{{ trace.status }}</td>
            <td>{{ number(trace.input_tokens) }}</td><td>{{ number(trace.output_tokens) }}</td><td>{{ number(trace.ms) }} ms</td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-else class="empty">No model calls in this session.</p>
  </section>
</template>
