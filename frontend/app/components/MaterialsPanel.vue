<script setup>
import { money, number } from '../utils/format.js'

const props = defineProps({ materials: { type: Array, required: true } })
const query = ref('')
const onlyShortages = ref(false)
const selectedId = ref('')
const sorted = computed(() => [...props.materials].sort((a, b) =>
  (a.shortage ?? Infinity) - (b.shortage ?? Infinity) || a.material.localeCompare(b.material),
))
const matches = computed(() => sorted.value.filter(item =>
  (!onlyShortages.value || item.shortage) &&
  `${item.material} ${item.name}`.toLowerCase().includes(query.value.trim().toLowerCase()),
))
</script>

<template>
  <section class="panel table-panel" aria-labelledby="materials-title">
    <div class="section-heading split">
      <div><h2 id="materials-title">Material requirements</h2><p>Earliest projected shortages appear first.</p></div>
      <div class="filters">
        <input v-model="query" type="search" placeholder="Search material" aria-label="Search material">
        <label class="check"><input v-model="onlyShortages" type="checkbox"> Shortages only</label>
      </div>
    </div>
    <div class="table-scroll">
      <table>
        <thead><tr><th>Material</th><th>Available</th><th>Promised → expected receipt</th><th>First shortage</th><th>Recommended purchase</th></tr></thead>
        <tbody>
          <template v-for="item in matches" :key="item.material">
          <tr :class="{ 'selected-row': selectedId === item.material }">
            <td><button class="text-button" type="button" :aria-expanded="selectedId === item.material"
                @click="selectedId = selectedId === item.material ? '' : item.material">{{ item.material }}</button><small>{{ item.name }}</small></td>
            <td>{{ number(item.stock) }}</td>
            <td>
              <div v-for="receipt in item.on_order" :key="receipt.id" class="receipt">
                <span>{{ number(receipt.qty) }} units</span>
                <span v-if="receipt.promised_arrival !== receipt.expected">
                  <s>Day {{ receipt.promised_arrival }}</s> → <strong>Day {{ receipt.expected }}</strong>
                </span>
                <strong v-else>Day {{ receipt.expected }}</strong>
              </div>
              <span v-if="!item.on_order.length" class="muted">—</span>
            </td>
            <td><span v-if="item.shortage" class="status warn">Day {{ item.shortage }}</span><span v-else class="muted">—</span></td>
            <td v-if="item.buy"><strong>{{ number(item.buy.qty) }} units · Day {{ item.buy.arrival }}</strong>
              <small>{{ item.buy.supplier }}<span v-if="item.buy.expedite"> · Expedite {{ money(item.buy.premium) }}</span></small>
            </td>
            <td v-else class="muted">—</td>
          </tr>
          <tr v-if="selectedId === item.material" class="forecast-row">
            <td colspan="5"><MaterialForecast :material="item" /></td>
          </tr>
          </template>
          <tr v-if="!matches.length"><td colspan="5" class="muted">No matching materials.</td></tr>
        </tbody>
      </table>
    </div>
  </section>
</template>
