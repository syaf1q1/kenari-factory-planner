<script setup>
import { number } from './utils/format.js'

const views = [
  { id: 'production', label: 'Production' },
  { id: 'materials', label: 'Materials' },
  { id: 'changes', label: 'Changes & inbox' },
  { id: 'results', label: 'Results' },
]
const snapshot = shallowRef(null)
const settings = shallowRef(null)
const currentView = ref('production')
const consent = ref(false)
const busy = ref(false)
const issue = ref('')
const feedback = ref('')
const practiceOpen = ref(false)
const scenario = ref('practice1.json')
let timer

const viewTitle = computed(() => currentView.value === 'production' ? 'Production overview' :
  views.find(view => view.id === currentView.value).label)
const canEdit = computed(() => settings.value?.can_edit === true)
const submitted = computed(() => snapshot.value?.briefing.clock.plan_submitted_today)
const approvals = computed(() => snapshot.value?.approvals ?? [])
const maySubmit = computed(() => canEdit.value && snapshot.value?.plan && !submitted.value && !busy.value &&
  !issue.value && (!approvals.value.length || consent.value))
const metrics = computed(() => {
  if (!snapshot.value) return []
  const data = snapshot.value
  const stations = data.stations ?? []
  const stopped = stations.filter(station => station.status === 'DOWN').length
  const atRisk = (data.orders ?? []).filter(order => order.risk)
  const day = data.briefing.day
  const shortages = (data.materials ?? []).filter(material => material.shortage != null)
  return [
    { label: 'Stations running', value: `${stations.length - stopped} / ${stations.length}`,
      note: `${stopped} down` },
    { label: 'Orders at risk', value: number(atRisk.length),
      note: `${atRisk.filter(order => order.due <= day).length} due today or overdue` },
    { label: 'Material shortages', value: number(shortages.length),
      note: `${shortages.filter(material => material.shortage <= day).length} needed today` },
  ]
})

async function api(path, options) {
  const response = await fetch(path, options)
  if (response.status === 401) {
    window.location.assign('/login')
    throw new Error('Sign in to continue.')
  }
  const content = await response.json()
  if (!response.ok) throw new Error(content.error || 'Could not complete the request.')
  return content
}

async function refresh() {
  try {
    if (!settings.value) settings.value = await api('/api/workspace')
    const next = await api('/api/snapshot')
    if (next.draft_id !== snapshot.value?.draft_id) consent.value = false
    snapshot.value = next
    issue.value = ''
  } catch (error) {
    issue.value = error.message
  }
}

async function action(path, body, message) {
  if (busy.value || !canEdit.value) return
  busy.value = true
  feedback.value = ''
  try {
    await api(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Planner-Token': settings.value.token },
      body: JSON.stringify(body),
    })
    feedback.value = message
  } catch (error) {
    feedback.value = error.message
  } finally {
    await refresh()
    busy.value = false
  }
}

function practice(name) {
  if (name === 'reset' && !window.confirm('Reset this practice run?')) return
  practiceOpen.value = false
  action('/api/practice', { action: name, scenario: scenario.value }, 'Practice draft updated.')
}

function review({ id, accept }) {
  action('/api/review', { id, accept_model: accept, draft_id: snapshot.value.draft_id }, 'Inbox review saved.')
}

function submit() {
  action('/api/submit', { draft_id: snapshot.value.draft_id, consent: consent.value },
    snapshot.value.briefing.clock.mode === 'auto' ? 'Plan accepted for the end of the shift.' : 'Plan applied to the simulator.')
}

onMounted(async () => {
  await refresh()
  timer = setInterval(() => { if (!busy.value) refresh() }, 2000)
})
onBeforeUnmount(() => clearInterval(timer))
</script>

<template>
  <div class="workspace">
    <header class="app-header">
      <a class="brand" href="/workspace/" aria-label="Kenari Electronics home">
        <span class="brand-mark" aria-hidden="true"></span>
        <span class="brand-wordmark"><strong>Kenari</strong><span>Electronics</span></span>
      </a>
      <nav aria-label="Planner views">
        <button v-for="view in views" :key="view.id" type="button" class="nav-link"
          :class="{ active: currentView === view.id }" :aria-current="currentView === view.id ? 'page' : undefined"
          @click="currentView = view.id">
          {{ view.label }}
        </button>
      </nav>
      <div v-if="settings" class="account">
        <span class="account-name">{{ canEdit ? 'Planner/Admin' : 'User · View-only' }}</span>
        <form method="post" action="/logout">
          <input type="hidden" name="token" :value="settings.token">
          <button class="sign-out-button" type="submit">Sign out</button>
        </form>
      </div>
    </header>

    <div class="stage">
      <main class="main">
        <section class="page-heading">
          <div>
            <h1>{{ viewTitle }}</h1>
            <p v-if="snapshot" class="scenario">{{ snapshot.report.scenario.replaceAll('_', ' ') }} · Day {{ Math.min(snapshot.briefing.day, snapshot.last_day) }} of {{ snapshot.last_day }}</p>
          </div>
          <div class="page-actions">
            <span class="connection" :class="{ disconnected: issue }">
              <i></i>{{ issue ? 'Disconnected' : snapshot ? 'Simulator connected' : 'Connecting' }}
            </span>
            <div v-if="canEdit && settings?.practice && snapshot" class="practice-control">
              <button class="button quiet" type="button" :aria-expanded="practiceOpen" @click="practiceOpen = !practiceOpen">Practice controls</button>
              <div v-if="practiceOpen" class="practice-menu">
                <label for="scenario">Scenario</label>
                <select id="scenario" v-model="scenario">
                  <option value="practice1.json">Practice 1</option>
                  <option value="practice2.json">Practice 2</option>
                  <option value="custom_demo.json">Custom demo</option>
                </select>
                <button class="button quiet" type="button" :disabled="busy" @click="practice('reset')">Reset selected scenario</button>
                <button class="button quiet" type="button" :disabled="busy || !snapshot.plan" @click="practice('breakdown')">Inject S2 breakdown</button>
                <button class="button quiet" type="button" :disabled="busy || !snapshot.plan" @click="practice('delay')">Inject supplier delay</button>
              </div>
            </div>
            <button v-if="canEdit && snapshot?.plan" class="button primary" type="button" :disabled="!maySubmit" @click="submit">
              {{ submitted ? 'Plan submitted' : 'Approve and submit' }}
            </button>
          </div>
        </section>

        <p v-if="issue || feedback" class="notice" role="status">{{ issue || feedback }}</p>
        <p v-if="!snapshot && !issue" class="muted" role="status">Loading the factory briefing…</p>

        <template v-if="snapshot">
          <section v-if="currentView === 'production' && snapshot.plan" class="metrics" aria-label="Planning summary">
            <article v-for="metric in metrics" :key="metric.label" class="metric">
              <p>{{ metric.label }}</p>
              <strong>{{ metric.value }}</strong>
              <small>{{ metric.note }}</small>
            </article>
          </section>
          <details v-if="canEdit && snapshot.plan && approvals.length" class="approval">
            <summary>{{ approvals.length }} items need planner acknowledgment</summary>
            <ul><li v-for="item in approvals" :key="item">{{ item }}</li></ul>
            <label><input v-model="consent" type="checkbox"> I reviewed the flagged decisions</label>
          </details>
          <ProductionPanel v-if="currentView === 'production' && snapshot.plan" :snapshot="snapshot"
            @open-view="currentView = $event" />
          <MaterialsPanel v-if="currentView === 'materials' && snapshot.plan" :materials="snapshot.materials" />
          <ChangesPanel v-if="currentView === 'changes'" :snapshot="snapshot" :busy="busy" :can-edit="canEdit" @review="review" />
          <ResultsPanel v-if="currentView === 'results'" :snapshot="snapshot" />
          <p v-if="!snapshot.plan && ['production', 'materials'].includes(currentView)" class="notice">Scenario complete. Open Results to see the final score.</p>
        </template>
      </main>
    </div>
  </div>
</template>
