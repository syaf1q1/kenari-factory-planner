<script setup>
import { factSummary } from '../utils/format.js'

const props = defineProps({
  snapshot: { type: Object, required: true },
  busy: Boolean,
  canEdit: Boolean,
})
defineEmits(['review'])
const allMessages = ref(false)
const allChanges = ref(false)
const messages = computed(() => [...props.snapshot.messages].reverse())
const changes = computed(() => [...(props.snapshot.order_changes ?? []), ...(props.snapshot.differences ?? [])])
const visibleMessages = computed(() => allMessages.value ? messages.value : messages.value.slice(0, 6))
const visibleChanges = computed(() => allChanges.value ? changes.value : changes.value.slice(0, 8))
const checks = computed(() => [
  ...(props.snapshot.adjustments ?? []),
  ...(props.snapshot.arrivals_today ?? []).map(row => `${row.po} arrived with ${row.qty} ${row.material} units.`),
  ...(props.snapshot.holds_today ?? []).map(row => `${row.qty} ${row.material} units held.`),
  ...[props.snapshot.overtime_note].filter(Boolean),
])

function columns(text) {
  const divider = text.indexOf(': ')
  const arrow = text.indexOf(' → ')
  if (divider === -1 || arrow === -1 || text.indexOf(' → ', arrow + 3) !== -1) return [text, '—', '—']
  return [text.slice(0, divider), text.slice(divider + 2, arrow), text.slice(arrow + 3).replace(/\.$/, '')]
}
</script>

<template>
  <div class="change-grid">
    <section class="panel table-panel" aria-labelledby="impact-title">
      <div class="section-heading"><div><h2 id="impact-title">Plan impact</h2><p>Changes recorded in the latest draft.</p></div></div>
      <div v-if="changes.length" class="table-scroll">
        <table>
          <thead><tr><th>Change</th><th>Before</th><th>After</th></tr></thead>
          <tbody><tr v-for="(line, index) in visibleChanges" :key="index">
            <td>{{ columns(line)[0] }}</td><td class="muted">{{ columns(line)[1] }}</td><td><strong>{{ columns(line)[2] }}</strong></td>
          </tr></tbody>
        </table>
      </div>
      <p v-else class="empty">No before-and-after changes for this draft.</p>
      <button v-if="changes.length > 8" class="text-button list-toggle" type="button" :aria-expanded="allChanges"
        @click="allChanges = !allChanges">{{ allChanges ? 'Show fewer changes' : 'Show all changes' }}</button>
      <details v-if="checks.length" class="demand">
        <summary>Simulator checks</summary>
        <ul><li v-for="line in checks" :key="line">{{ line }}</li></ul>
      </details>
    </section>
    <section class="panel message-panel" aria-labelledby="inbox-title">
      <div class="section-heading"><div><h2 id="inbox-title">Inbox</h2><p>{{ messages.length }} briefing messages</p></div></div>
      <p v-if="!messages.length" class="empty">No messages received yet.</p>
      <details v-for="(row, index) in visibleMessages" :key="row.message.id" class="message" :open="index === 0">
        <summary class="message-title">
          <strong>{{ row.message.from_ || 'Factory inbox' }} <small>· Day {{ row.message.day }}</small></strong>
          <span class="status" :class="row.review && !row.reviewed ? 'warn' : 'up'">
            {{ row.reviewed ? 'Reviewed' : row.review ? 'Review' : row.source }}
          </span>
        </summary>
        <small>{{ row.message.channel }} · {{ row.message.id }}</small>
        <blockquote>{{ row.message.text }}</blockquote>
        <p class="extracted">{{ factSummary(row.fact) }}</p>
        <p v-if="row.proposed && !row.reviewed">Model proposal · {{ factSummary(row.proposed) }}</p>
        <div v-if="canEdit && row.review && !row.reviewed && snapshot.plan" class="review-actions">
          <button v-if="row.proposed" class="button quiet" type="button" :disabled="busy"
            @click="$emit('review', { id: row.message.id, accept: true })">Apply proposal</button>
          <button class="button quiet" type="button" :disabled="busy"
            @click="$emit('review', { id: row.message.id, accept: false })">{{ row.proposed ? 'Keep current fact' : 'Mark reviewed' }}</button>
        </div>
      </details>
      <button v-if="messages.length > 6" class="text-button list-toggle" type="button" :aria-expanded="allMessages"
        @click="allMessages = !allMessages">{{ allMessages ? 'Show recent messages' : 'Show all messages' }}</button>
    </section>
  </div>
</template>
