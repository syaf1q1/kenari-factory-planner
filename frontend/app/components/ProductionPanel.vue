<script setup>
import { money, number } from '../utils/format.js'

const props = defineProps({ snapshot: { type: Object, required: true } })
defineEmits(['open-view'])
const currentStation = ref(props.snapshot.stations.find(row => row.status === 'DOWN')?.station ??
  props.snapshot.stations[0]?.station)
const onlyRisk = ref(false)
const query = ref('')
const station = computed(() => props.snapshot.stations.find(row => row.station === currentStation.value))
const interrupted = computed(() => props.snapshot.stations.filter(row => row.status !== 'UP'))
const urgentMaterial = computed(() => [...props.snapshot.materials]
  .filter(row => row.shortage != null).sort((a, b) => a.shortage - b.shortage)[0])
const lateReceipt = computed(() => urgentMaterial.value?.on_order.find(row => row.expected > row.promised_arrival))
const requiresReview = computed(() => props.snapshot.briefing.clock.plan_submitted_today
  ? [] : props.snapshot.approvals ?? [])
const orders = computed(() => props.snapshot.orders.filter(order =>
  (!onlyRisk.value || order.risk) &&
  `${order.id} ${order.product}`.toLowerCase().includes(query.value.trim().toLowerCase()),
))

function load(station) {
  return station.capacity ? Math.min(100, station.used / station.capacity * 100) : 0
}
</script>

<template>
  <section class="production-grid" aria-label="Station planning">
    <div class="panel station-panel">
      <div class="section-heading"><h2>Station capacity</h2><span class="muted compact">Planned load</span></div>
      <div class="stations">
        <button v-for="row in snapshot.stations" :key="row.station" class="station"
          type="button" :class="{ selected: currentStation === row.station }" :aria-pressed="currentStation === row.station"
          @click="currentStation = row.station">
          <span class="station-code">{{ row.station }}</span>
          <span class="station-name">{{ row.name }}</span>
          <span class="capacity-bar" aria-hidden="true"><span :style="{ width: load(row) + '%' }"></span></span>
          <span v-if="row.status === 'UP'" class="station-caption">{{ Math.round(load(row)) }}% loaded</span>
          <span v-else class="status" :class="row.status.toLowerCase()">{{ row.status.toLowerCase() }}</span>
        </button>
      </div>
      <p v-if="station" class="station-note muted" aria-live="polite">
        {{ station.station }} · {{ number(station.used) }} of {{ number(station.capacity) }} min planned
        <span v-if="station.return_day"> · Estimated return Day {{ station.return_day }}</span>
      </p>
    </div>
    <article class="panel attention-panel">
      <div class="section-heading"><h2>Needs attention</h2></div>
      <div v-if="interrupted.length" class="attention-item">
        <strong><span :class="interrupted[0].status === 'DOWN' ? 'negative' : 'warning'">{{ interrupted[0].status === 'DOWN' ? 'Station down' : 'Reduced capacity' }}</span> · {{ interrupted.map(row => row.station).join(', ') }}</strong>
        <p>{{ interrupted[0].return_day ? `${interrupted[0].station} estimated back on Day ${interrupted[0].return_day}.` : 'Check the station list for remaining capacity.' }}</p>
      </div>
      <div v-if="urgentMaterial" class="attention-item">
        <strong class="warning">Shortage · {{ urgentMaterial.material }}</strong>
        <p>Projected Day {{ urgentMaterial.shortage }}.<span v-if="lateReceipt"> Receipt moved from Day {{ lateReceipt.promised_arrival }} to Day {{ lateReceipt.expected }}.</span></p>
        <button type="button" class="text-button" @click="$emit('open-view', 'materials')">Open materials</button>
      </div>
      <div v-if="requiresReview.length" class="attention-item">
        <strong class="warning">Planner review · {{ requiresReview.length }} {{ requiresReview.length === 1 ? 'item' : 'items' }}</strong>
        <p>{{ requiresReview[0] }}</p>
        <button type="button" class="text-button" @click="$emit('open-view', 'changes')">Open changes</button>
      </div>
      <p v-if="!interrupted.length && !urgentMaterial && !requiresReview.length" class="muted">No active disruptions or review items.</p>
    </article>
  </section>

  <details v-if="station" class="panel station-detail">
    <summary>{{ station.station }} · Shift details</summary>
    <p class="station-usage">{{ number(station.overtime) }} min overtime<span v-if="station.future.length"> · Tomorrow {{ number(station.future[0].capacity) }} min</span></p>
      <div class="shift-grid">
        <div>
          <h3>Today's runs</h3>
          <ul v-if="station.runs.length" class="runs">
            <li v-for="run in station.runs" :key="run.order"><strong>{{ run.order }}</strong><span>{{ number(run.requested) }} planned · {{ number(run.done) }} good</span></li>
          </ul>
          <p v-else class="muted">No runs scheduled.</p>
        </div>
        <div>
          <h3>Tomorrow's preview</h3>
          <ul v-if="station.tomorrow_runs.length" class="runs">
            <li v-for="run in station.tomorrow_runs" :key="run.order"><strong>{{ run.order }}</strong><span>{{ number(run.qty) }} projected</span></li>
          </ul>
          <p v-else class="muted">No runs projected.</p>
        </div>
      </div>
      <details v-if="station.future.length > 1" class="capacity-outlook">
        <summary>Capacity outlook</summary>
        <ul class="runs">
          <li v-for="shift in station.future" :key="shift.day">
            <strong>Day {{ shift.day }}</strong><span>{{ number(shift.capacity) }} min</span>
          </li>
        </ul>
      </details>
  </details>

  <section class="panel table-panel" aria-labelledby="orders-title">
    <div class="section-heading split">
      <div><h2 id="orders-title">Production queue</h2><p>{{ orders.length }} orders shown</p></div>
      <div class="filters">
        <input v-model="query" type="search" placeholder="Search order or product" aria-label="Search order or product">
        <label class="check"><input v-model="onlyRisk" type="checkbox"> At risk only</label>
      </div>
    </div>
    <div class="table-scroll">
      <table>
        <thead><tr><th>Order</th><th>Due</th><th>Daily penalty</th><th>Work by station</th><th>Finished after plan</th><th>Risk</th></tr></thead>
        <tbody>
          <tr v-for="order in orders" :key="order.id">
            <td><strong>{{ order.id }}</strong><small>{{ order.product }} <span v-if="order.rush" class="status warn">Rush</span></small></td>
            <td>Day {{ order.due }}</td>
            <td>{{ money(order.penalty_per_day) }}</td>
            <td><details class="order-route"><summary>{{ Object.entries(order.wip).filter(([, units]) => units > 0).length }} of {{ Object.keys(order.wip).length }} stations started</summary>
              <span v-for="(units, key) in order.wip" :key="key" class="wip">{{ key }} {{ number(units) }}</span>
            </details></td>
            <td>{{ number(order.projected) }} / {{ number(order.qty) }}</td>
            <td><template v-if="order.risk"><span class="status warn">At risk</span><small>{{ order.blockers.join(', ') || 'Work remaining close to due date' }}</small></template><span v-else class="muted">—</span></td>
          </tr>
          <tr v-if="!orders.length"><td colspan="6" class="muted">No matching orders.</td></tr>
        </tbody>
      </table>
    </div>
  </section>
</template>
