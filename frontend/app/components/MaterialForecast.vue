<script setup>
import { number } from '../utils/format.js'

const props = defineProps({ material: { type: Object, required: true } })
const expanded = ref(false)
const days = computed(() => expanded.value ? props.material.timeline : props.material.timeline.slice(0, 7))
</script>

<template>
  <section class="forecast">
    <h3>{{ material.material }} · Projected inventory</h3>
    <p class="muted">Balance before recommended purchases.</p>
    <table>
      <thead><tr><th>Day</th><th>Required</th><th>Incoming</th><th>Projected balance</th></tr></thead>
      <tbody><tr v-for="point in days" :key="point.day">
        <td>Day {{ point.day }}</td><td>{{ number(point.required) }}</td><td>{{ number(point.incoming) }}</td>
        <td :class="{ negative: point.balance < 0 }">{{ number(point.balance) }}</td>
      </tr></tbody>
    </table>
    <button v-if="material.timeline.length > 7" class="text-button" type="button" :aria-expanded="expanded"
      @click="expanded = !expanded">{{ expanded ? 'Show first 7 days' : 'Show full forecast' }}</button>
    <details v-if="material.needs.length" class="forecast-demand">
      <summary>Demand by order and forecast</summary>
      <ul><li v-for="need in material.needs" :key="need.order">{{ need.order }} · {{ number(need.qty) }}</li></ul>
    </details>
  </section>
</template>
