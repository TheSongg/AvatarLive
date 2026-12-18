<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { locale, setLocale, t } from './i18n'

const api = import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000'
const assets = ref<any[]>([])
const platformStatus = ref<any>({ enabled: false, configured: false, connected: false, status: 'not_configured' })
const state = ref<any>({ status: 'connecting', queue: [], history: [] })
const basePreview = ref<HTMLVideoElement | null>(null)
const p0Preview = ref<HTMLVideoElement | null>(null)
const streamUrl = (assetId: string) => api + '/api/assets/' + encodeURIComponent(assetId) + '/stream'
function syncPreview(event: Event, cursor = 0, paused = false) {
  const video = event.target as HTMLVideoElement
  if (Number.isFinite(cursor) && cursor > 0 && Math.abs(video.currentTime - cursor) > 0.75) {
    video.currentTime = Math.min(cursor, Math.max(0, video.duration || cursor))
  }
  if (paused) video.pause()
  else void video.play().catch(() => { /* muted autoplay may still be blocked by browser policy */ })
}
watch(() => state.value.current?.id, async () => {
  await nextTick()
  const video = basePreview.value
  if (!video) return
  const cursor = Number(state.value.current_cursor || 0)
  if (cursor > 0 && Number.isFinite(cursor)) video.currentTime = cursor
  if (state.value.paused) video.pause()
  else void video.play().catch(() => {})
})
watch(() => state.value.p0_current?.id, async () => {
  await nextTick()
  const video = p0Preview.value
  if (video) void video.play().catch(() => {})
})
watch(() => [state.value.paused, state.value.current_cursor], ([paused, cursor]) => {
  const video = basePreview.value
  if (!video) return
  if (paused) video.pause()
  else {
    const target = Number(cursor || 0)
    if (target > 0 && Math.abs(video.currentTime - target) > 1.5) video.currentTime = target
    void video.play().catch(() => {})
  }
})

const events = ref<any[]>([])
const auditEvents = ref<any[]>([])
const auditDecision = ref('')
const auditError = ref('')
const error = ref('')
const online = ref(false)
const busy = ref(false)
const scanReport = ref<any>(null)
const rules = ref<any[]>([])
const aiStatus = ref<any>({ enabled: false, configured: false, model: null })
const editingRuleId = ref<string | null>(null)
const editingAssetId = ref<string | null>(null)
const assetForm = ref<any>({ title: '', asset_type: 'interaction', tags: '' })
const ruleForm = ref<any>({
  name: '', event_type: 'gift', platform: '', conditions: '{}',
  asset_type: 'thanks', asset_tags: '', playback_priority: 0,
  rule_order: 0, enabled: true
})

async function refresh() {
  try {
    const [a, s, r, history, ai, douyin] = await Promise.all([
      fetch(api + '/api/assets?include_disabled=true').then(r => r.json()),
      fetch(api + '/api/playback').then(r => r.json()),
      fetch(api + '/api/event-rules').then(r => r.json()),
      fetch(api + '/api/events?limit=100' + (auditDecision.value ? '&decision=' + encodeURIComponent(auditDecision.value) : '')).then(r => r.json()),
      fetch(api + '/api/ai/status').then(r => r.json()),
      fetch(api + '/api/platforms/douyin/status').then(r => r.json())
    ])
    assets.value = a
    state.value = s
    rules.value = r
    auditEvents.value = history
    aiStatus.value = ai
    platformStatus.value = douyin
    auditError.value = ''
    online.value = true
    error.value = ''
  } catch {
    online.value = false
    error.value = t('Backend unavailable. Check API URL and backend status.')
  }
}
async function loadAudit() {
  try {
    const query = auditDecision.value ? '&decision=' + encodeURIComponent(auditDecision.value) : ''
    const response = await fetch(api + '/api/events?limit=100' + query)
    if (!response.ok) throw new Error(t('Could not load event history'))
    auditEvents.value = await response.json()
    auditError.value = ''
  } catch (e: any) {
    auditError.value = e.message || t('Could not load event history')
  }
}
function formatTimestamp(value: number) {
  return new Date(value * 1000).toLocaleString(locale.value === 'zh-CN' ? 'zh-CN' : 'en-AU')
}

function assetTypeLabel(value: string) {
  const labels: Record<string, string> = {
    song: 'Song', welcome: 'Welcome', thanks: 'Thanks',
    interaction: 'Interaction', standby: 'Standby', other: 'Other'
  }
  return t(labels[value] || value)
}

function formatDuration(value: number | null | undefined) {
  const seconds = Math.max(0, Math.floor(Number(value) || 0))
  const hours = Math.floor(seconds / 3600)
  const minutes = Math.floor((seconds % 3600) / 60)
  const remainder = seconds % 60
  return hours > 0
    ? [hours, minutes, remainder].map(part => String(part).padStart(2, '0')).join(':')
    : [minutes, remainder].map(part => String(part).padStart(2, '0')).join(':')
}

const queuedDuration = computed(() =>
  (state.value.queue || []).reduce((total: number, item: any) => total + (Number(item.duration) || 0), 0)
)
function decisionLabel(value: string) {
  const labels: Record<string, string> = {
    queued: 'Queued', unmatched: 'Unmatched', rate_limited: 'Rate limited',
    rejected: 'Rejected', duplicate: 'Duplicate', ai_error: 'AI error'
  }
  return t(labels[value] || value)
}

async function action(path: string, method = 'POST') {
  if (busy.value) return
  busy.value = true
  try {
    const r = await fetch(api + path, { method })
    if (!r.ok) {
      const body = await r.json().catch(() => ({}))
      throw new Error(body.detail || body.message || t('Playback action failed'))
    }
    await refresh()
  } catch (e: any) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
async function scan() {
  if (busy.value) return
  busy.value = true
  scanReport.value = null
  try {
    const r = await fetch(api + '/api/assets/scan', { method: 'POST' })
    const body = await r.json()
    if (!r.ok) throw new Error(body.detail || t('Media scan failed'))
    scanReport.value = body
    await refresh()
  } catch (e: any) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
async function saveRule() {
  if (busy.value) return
  busy.value = true
  try {
    const conditions = JSON.parse(ruleForm.value.conditions || '{}')
    if (!conditions || Array.isArray(conditions) || typeof conditions !== 'object') {
      throw new Error(t('Conditions must be a JSON object'))
    }
    const payload = {
      name: ruleForm.value.name,
      event_type: ruleForm.value.event_type,
      platform: ruleForm.value.platform.trim() || null,
      conditions,
      asset_type: ruleForm.value.asset_type,
      asset_tags: ruleForm.value.asset_tags.split(',').map((tag: string) => tag.trim()).filter(Boolean),
      playback_priority: Number(ruleForm.value.playback_priority),
      rule_order: Number(ruleForm.value.rule_order),
      enabled: Boolean(ruleForm.value.enabled)
    }
    const path = editingRuleId.value
      ? '/api/event-rules/' + encodeURIComponent(editingRuleId.value)
      : '/api/event-rules'
    const r = await fetch(api + path, {
      method: editingRuleId.value ? 'PUT' : 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    })
    const body = await r.json().catch(() => ({}))
    if (!r.ok) throw new Error(body.detail || t('Could not save event rule'))
    resetRule()
    await refresh()
  } catch (e: any) {
    error.value = e instanceof SyntaxError ? t('Conditions must contain valid JSON') : e.message
  } finally {
    busy.value = false
  }
}
function editRule(rule: any) {
  editingRuleId.value = rule.id
  ruleForm.value = {
    name: rule.name, event_type: rule.event_type, platform: rule.platform || '',
    conditions: JSON.stringify(rule.conditions, null, 2),
    asset_type: rule.asset_type, asset_tags: (rule.asset_tags || []).join(', '),
    playback_priority: rule.playback_priority, rule_order: rule.rule_order,
    enabled: rule.enabled
  }
}
function resetRule() {
  editingRuleId.value = null
  ruleForm.value = {
    name: '', event_type: 'gift', platform: '', conditions: '{}',
    asset_type: 'thanks', asset_tags: '', playback_priority: 0,
    rule_order: 0, enabled: true
  }
}
async function deleteRule(rule: any) {
  if (rule.id.startsWith('builtin:') || busy.value) return
  if (!window.confirm(t('Delete rule') + ' "' + rule.name + '"?')) return
  busy.value = true
  try {
    const r = await fetch(api + '/api/event-rules/' + encodeURIComponent(rule.id), { method: 'DELETE' })
    const body = await r.json().catch(() => ({}))
    if (!r.ok) throw new Error(body.detail || t('Could not delete event rule'))
    if (editingRuleId.value === rule.id) resetRule()
    await refresh()
  } catch (e: any) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
async function toggleRule(rule: any) {
  if (busy.value) return
  busy.value = true
  try {
    const payload = {
      name: rule.name, event_type: rule.event_type, platform: rule.platform,
      conditions: rule.conditions, asset_type: rule.asset_type,
      asset_tags: rule.asset_tags, playback_priority: rule.playback_priority,
      rule_order: rule.rule_order, enabled: !rule.enabled
    }
    const r = await fetch(api + '/api/event-rules/' + encodeURIComponent(rule.id), {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    })
    const body = await r.json().catch(() => ({}))
    if (!r.ok) throw new Error(body.detail || t('Could not update event rule'))
    await refresh()
  } catch (e: any) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}

async function saveAsset() {
  if (!editingAssetId.value || busy.value) return
  busy.value = true
  try {
    const response = await fetch(api + '/api/assets/' + encodeURIComponent(editingAssetId.value), {
      method: 'PATCH', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        title: assetForm.value.title, asset_type: assetForm.value.asset_type,
        tags: assetForm.value.tags.split(',').map((tag: string) => tag.trim()).filter(Boolean)
      })
    })
    const body = await response.json().catch(() => ({}))
    if (!response.ok) throw new Error(body.detail || t('Could not update asset'))
    resetAsset()
    await refresh()
  } catch (e: any) { error.value = e.message }
  finally { busy.value = false }
}
function editAsset(asset: any) {
  editingAssetId.value = asset.id
  assetForm.value = { title: asset.title, asset_type: asset.asset_type, tags: (asset.tags || []).join(', ') }
}
function resetAsset() {
  editingAssetId.value = null
  assetForm.value = { title: '', asset_type: 'interaction', tags: '' }
}
async function toggleAsset(asset: any) {
  if (busy.value) return
  busy.value = true
  try {
    const response = await fetch(api + '/api/assets/' + encodeURIComponent(asset.id), {
      method: 'PATCH', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled: !asset.enabled })
    })
    const body = await response.json().catch(() => ({}))
    if (!response.ok) throw new Error(body.detail || t('Could not update asset'))
    await refresh()
  } catch (e: any) { error.value = e.message }
  finally { busy.value = false }
}
async function removeAsset(asset: any) {
  if (busy.value || !window.confirm(t('Remove asset record') + ' "' + asset.title + '"? ' + t('The video file will be kept.'))) return
  busy.value = true
  try {
    const response = await fetch(api + '/api/assets/' + encodeURIComponent(asset.id), { method: 'DELETE' })
    const body = await response.json().catch(() => ({}))
    if (!response.ok) throw new Error(body.detail || t('Could not delete asset'))
    if (editingAssetId.value === asset.id) resetAsset()
    await refresh()
  } catch (e: any) { error.value = e.message }
  finally { busy.value = false }
}

async function enqueue(id: string) {
  await action('/api/playback/queue/' + id)
}
const grouped = computed(() => {
  const map: Record<string, any[]> = {}
  for (const a of assets.value) (map[a.asset_type] ||= []).push(a)
  return map
})
let socket: WebSocket | undefined
let poll: number
onMounted(() => {
  refresh()
  poll = window.setInterval(refresh, 3000)
  try {
    socket = new WebSocket(api.replace(/^http/, 'ws') + '/ws')
    socket.onmessage = e => {
      const item = JSON.parse(e.data)
      if (item.type === 'platform_status' && item.platform === 'douyin') { platformStatus.value = item; return }
      if (item.type === 'playback_progress') {
        if (state.value.current?.id === item.item_id) {
          state.value.current_cursor = item.position
          state.value.status = item.status
          state.value.paused = item.paused
        }
        return
      }
      events.value.unshift(item)
      events.value = events.value.slice(0, 30)
      if (['playback_started', 'playback_finished', 'playback_interrupted', 'playback_skipped', 'queue_updated', 'queue_cleared', 'playback_paused', 'playback_resumed', 'p0_overlay_starting', 'p0_overlay_started', 'p0_overlay_finished', 'p0_overlay_error', 'p0_overlay_skip_requested'].includes(item.type)) refresh()
    }
  } catch { /* polling remains available */ }
})
onUnmounted(() => { window.clearInterval(poll); socket?.close() })
</script>

<template>
  <main class="shell">
    <header class="top">
      <div class="brand"><h1>AvatarLive</h1><p>{{ t('AI-powered digital human live streaming automation') }}</p></div>
      <div class="top-actions"><div class="language-switch"><button :class="{ selected: locale === 'zh-CN' }" @click="setLocale('zh-CN')">中文</button><button :class="{ selected: locale === 'en' }" @click="setLocale('en')">EN</button></div><div class="status" :class="{ online }"><i></i>{{ online ? t('Backend connected') : t('Disconnected') }}</div></div>
    </header>
    <div class="notice"><strong>{{ t('Pre-produced media only.') }}</strong> {{ t('This release plays existing digital-human video files. It does not generate video in real time.') }}</div>
    <p v-if="error" class="error">{{ error }}</p>
    <p v-if="state.last_error" class="error">{{ t('Player error:') }} {{ state.last_error }}</p>
    <div class="dashboard-grid">
    <section class="preview-layout">
      <article class="panel preview-panel">
        <div class="panel-head">
          <div><h2>{{ t('Browser video preview') }}</h2><small>{{ t('Preview of the pre-produced clip selected by the playback scheduler') }}</small></div>
          <span class="preview-state">{{ state.current ? (state.paused ? t('Paused') : t('Playing')) : t('Waiting for video') }}</span>
        </div>
        <div class="preview-screen">
          <video
            v-if="state.current?.asset_id"
            ref="basePreview"
            :key="state.current.id"
            :src="streamUrl(state.current.asset_id)"
            autoplay muted playsinline
            @loadedmetadata="syncPreview($event, state.current_cursor, state.paused)"
          ></video>
          <video
            v-if="state.p0_current?.asset_id"
            ref="p0Preview"
            class="p0-preview-video"
            :key="'p0-' + state.p0_current.id"
            :src="streamUrl(state.p0_current.asset_id)"
            autoplay muted playsinline
          ></video>
          <div v-if="!state.current" class="preview-empty">
            <b>{{ t('No video is currently scheduled') }}</b>
            <span>{{ t('The preview will start automatically when a clip enters playback.') }}</span>
          </div>
          <span v-if="state.p0_current" class="preview-p0-label">{{ t('P0 priority interruption') }}</span>
        </div>
        <div class="preview-footnote">{{ t('Browser preview is muted. OBS remains the official live output and handles broadcast audio.') }}</div>
      </article>
      <aside class="panel preview-details">
        <h2>{{ t('Current clip') }}</h2>
        <div class="preview-detail"><small>{{ t('Title') }}</small><b>{{ state.p0_current?.title || state.current?.title || '—' }}</b></div>
        <div class="preview-detail"><small>{{ t('Playback source') }}</small><b>{{ state.engine === 'obs' ? 'OBS + browser preview' : t('Browser preview / simulation') }}</b></div>
        <div class="preview-detail"><small>{{ t('Priority') }}</small><b>{{ state.p0_current ? 'P0' : state.current ? 'P' + state.current.priority : '—' }}</b></div>
        <div class="preview-detail"><small>{{ t('Queue') }}</small><b>{{ (state.queue || []).length }} {{ t('videos waiting') }}</b></div>
        <div class="preview-detail"><small>{{ t('Preview transport') }}</small><b>HTTP Range</b></div>
      </aside>
    </section>
    <section class="stats">
      <article><span>{{ t('Playback') }}</span><b>{{ state.status || '—' }}</b></article>
      <article><span>{{ t('Player engine') }}</span><b>{{ state.engine === 'obs' ? 'OBS' : 'Simulation' }}</b></article>
      <article><span>{{ t('Media assets') }}</span><b>{{ assets.length }}</b></article>
      <article><span>{{ t('Queued items') }}</span><b>{{ state.queue?.length || 0 }}</b></article>
      <article><span>{{ t('Recent events') }}</span><b>{{ events.length }}</b></article>
      <article><span>{{ t('AI intent') }}</span><b>{{ aiStatus.enabled ? (aiStatus.configured ? t('Ready') : t('Configuration missing')) : t('Disabled') }}</b><small>{{ aiStatus.model || t('No model configured') }}</small></article>
      <article><span>{{ t('Douyin connection') }}</span><b>{{ platformStatus.connected ? t('Connected') : (platformStatus.enabled ? t('Reconnecting') : t('Not configured')) }}</b><small>{{ platformStatus.live_id ? t('Room') + ': ' + platformStatus.live_id : t('Set DOUYINLIVE_ROOM_ID') }}</small></article>
    </section>
    <section class="admin-heading"><div><h2>{{ t('Backend management') }}</h2><small>{{ t('Playback, media, rules and live event operations') }}</small></div></section>
    <div class="admin-workspace">
      <div class="admin-main">
    <section class="columns">
      <article class="panel">
        <div class="panel-head"><div><h2>{{ t('Now playing') }}</h2><small>{{ t('Current playback state') }}</small></div><button @click="refresh">{{ t('Refresh') }}</button></div>
        <div v-if="state.current" class="current"><span class="pulse"></span><div><b>{{ state.current.title }}</b><small>{{ state.current.asset_type }} · priority {{ state.current.priority }}</small></div></div>
        <div v-else class="empty">{{ t('No active clip') }}</div>
        <div v-if="state.p0_current" class="current p0-current">
          <span class="pulse"></span>
          <div><b>{{ t('P0 overlay') }} · {{ state.p0_current.title }}</b><small>{{ t('Base video continues playing underneath') }}</small></div>
        </div>
        <div class="controls">
          <button :disabled="busy || !state.current || state.paused" @click="action('/api/playback/pause')">{{ t('Pause') }}</button>
          <button :disabled="busy || !state.paused" @click="action('/api/playback/resume')">{{ t('Resume') }}</button>
          <button :disabled="busy || (!state.current && !state.p0_current)" @click="action('/api/playback/skip')">{{ t('Skip current') }}</button>
          <button :disabled="busy || !state.queue?.length" @click="action('/api/playback/queue', 'DELETE')">{{ t('Clear queue') }}</button>
          <button :disabled="busy || !state.can_retry" @click="action('/api/playback/retry')">{{ t('Retry failed') }}</button>
        </div>
        <div class="queue-heading">
          <div>
            <h3>{{ t('Playback queue') }}</h3>
            <small>{{ (state.queue || []).length }} {{ t('videos waiting') }} · {{ t('Total duration') }} {{ formatDuration(queuedDuration) }}</small>
          </div>
          <span class="queue-count">{{ (state.queue || []).length }}</span>
        </div>
        <ol v-if="state.queue?.length" class="pending-queue">
          <li v-for="(item, i) in state.queue" :key="item.id" class="pending-item">
            <span class="number">{{ i + 1 }}</span>
            <div class="pending-info">
              <b>{{ item.title }}</b>
              <small>{{ assetTypeLabel(item.asset_type) }} · P{{ item.priority }} · {{ formatDuration(item.duration) }}</small>
            </div>
            <span class="pending-duration">{{ formatDuration(item.duration) }}</span>
          </li>
        </ol>
        <div v-else class="empty queue-empty">{{ t('Queue is empty') }}</div>
      </article>
      <article class="panel">
        <div class="panel-head"><div><h2>{{ t('Media library') }}</h2><small>{{ t('Pre-produced digital-human clips') }}</small></div><button class="primary" @click="scan">{{ t('Scan media') }}</button></div>
        <div v-if="scanReport" class="scan-report">{{ t('Scan complete:') }} {{ scanReport.scanned }} {{ t('checked') }} · {{ scanReport.indexed }} {{ t('added') }} · {{ scanReport.skipped?.length || 0 }} {{ t('invalid') }}</div>
        <div v-if="scanReport?.skipped?.length" class="scan-errors"><div v-for="failure in scanReport.skipped" :key="failure.path">{{ failure.path }} — {{ failure.reason }}</div></div>
        <div v-for="(items, type) in grouped" :key="type">
          <h3 class="group-title">{{ type }} <span>{{ items.length }}</span></h3>
          <div v-for="asset in items" :key="asset.id" class="list-row" :class="{ 'asset-disabled': !asset.enabled }">
            <div class="asset-icon">▶</div><div class="grow"><b>{{ asset.title }} <small v-if="!asset.enabled" class="asset-state">{{ t('Disabled') }}</small></b><small>{{ asset.path }}</small><small>{{ asset.width || '—' }}×{{ asset.height || '—' }} · {{ asset.fps || '—' }} fps · {{ asset.duration ? Math.round(asset.duration) + 's' : 'duration unknown' }} · {{ asset.video_codec || 'codec unknown' }} · {{ asset.audio_codec ? 'audio: ' + asset.audio_codec : 'no audio stream' }}</small></div>
            <div class="asset-controls"><button :disabled="busy || !asset.enabled" @click="enqueue(asset.id)">{{ t('Queue') }}</button><button :disabled="busy" @click="editAsset(asset)">{{ t('Edit') }}</button><button :disabled="busy" @click="toggleAsset(asset)">{{ asset.enabled ? t('Disable') : t('Enable') }}</button><button :disabled="busy" @click="removeAsset(asset)">{{ t('Delete') }}</button></div>
          </div>
        </div>
        <div v-if="!assets.length" class="empty">{{ t('No media indexed. Put files in the media folders, then scan.') }}</div>
        <form v-if="editingAssetId" class="asset-form" @submit.prevent="saveAsset">
          <h3>{{ t('Edit asset') }}</h3>
          <label>{{ t('Asset title') }}<input v-model="assetForm.title" required maxlength="200"></label>
          <label>{{ t('Asset type') }}<select v-model="assetForm.asset_type"><option value="song">{{ t('Song') }}</option><option value="welcome">{{ t('Welcome') }}</option><option value="thanks">{{ t('Thanks') }}</option><option value="interaction">{{ t('Interaction') }}</option><option value="standby">{{ t('Standby') }}</option><option value="other">{{ t('Other') }}</option></select></label>
          <label>{{ t('Tags') }}<input v-model="assetForm.tags" :placeholder="t('Separate tags with commas')"></label>
          <small class="form-hint">{{ t('Changing asset type revalidates the media file. Assets in playback cannot be edited or removed.') }}</small>
          <div class="form-actions"><button class="primary" type="submit" :disabled="busy">{{ t('Save changes') }}</button><button type="button" @click="resetAsset">{{ t('Cancel') }}</button></div>
        </form>
      </article>
    </section>
    <section class="panel rules-panel">
      <div class="panel-head">
        <div><h2>{{ t('Event rules') }}</h2><small>{{ t('Map live events to pre-produced clips and playback priority') }}</small></div>
        <button @click="resetRule">{{ t('New rule') }}</button>
      </div>
      <div class="rules-layout">
        <div class="rules-list">
          <div v-for="rule in rules" :key="rule.id" class="rule-row">
            <div class="grow">
              <b>{{ rule.name }}</b>
              <small>{{ rule.platform || t('All platforms') }} · {{ rule.event_type }} → {{ rule.asset_type }} · P{{ rule.playback_priority }}</small>
              <small v-if="Object.keys(rule.conditions || {}).length">{{ t('Conditions:') }} {{ JSON.stringify(rule.conditions) }}</small>
              <small v-if="rule.asset_tags?.length">{{ t('Required tags:') }} {{ rule.asset_tags.join(', ') }}</small>
            </div>
            <span class="rule-state" :class="{ disabled: !rule.enabled }">{{ rule.enabled ? t('Enabled') : t('Disabled') }}</span>
            <button :disabled="busy" @click="editRule(rule)">{{ t('Edit') }}</button>
            <button :disabled="busy" @click="toggleRule(rule)">{{ rule.enabled ? t('Disable') : t('Enable') }}</button>
            <button v-if="!rule.id.startsWith('builtin:')" :disabled="busy" @click="deleteRule(rule)">{{ t('Delete') }}</button>
            <small v-else class="built-in">{{ t('Built-in') }}</small>
          </div>
          <div v-if="!rules.length" class="empty">{{ t('No event rules loaded') }}</div>
        </div>
        <form class="rule-form" @submit.prevent="saveRule">
          <h3>{{ editingRuleId ? t('Edit rule') : t('Create rule') }}</h3>
          <label>{{ t('Rule name') }}<input v-model="ruleForm.name" required maxlength="120" :placeholder="t('High value gift thanks')"></label>
          <div class="form-pair">
            <label>{{ t('Event type') }}
              <select v-model="ruleForm.event_type">
                <option value="gift">{{ t('Gift') }}</option><option value="membership">{{ t('Paid membership') }}</option>
                <option value="fan_club_join">{{ t('Fan club join') }}</option><option value="super_chat">{{ t('Super chat') }}</option>
                <option value="song_request">{{ t('Song request') }}</option><option value="follow">{{ t('Follow') }}</option>
                <option value="join">{{ t('Ordinary join') }}</option><option value="chat">{{ t('Chat') }}</option><option value="like">{{ t('Like') }}</option>
              </select>
            </label>
            <label>{{ t('Platform') }}<input v-model="ruleForm.platform" :placeholder="t('Any platform')"></label>
          </div>
          <label>{{ t('Conditions JSON') }}<textarea v-model="ruleForm.conditions" rows="4" spellcheck="false"></textarea></label>
          <small class="form-hint">{{ t('Keys: gift_name, membership_kind, membership_level, min_amount, max_amount, min_gift_count, text_contains.') }}</small>
          <div class="form-pair">
            <label>{{ t('Asset type') }}
              <select v-model="ruleForm.asset_type">
                <option value="thanks">{{ t('Thanks') }}</option><option value="welcome">{{ t('Welcome') }}</option>
                <option value="interaction">{{ t('Interaction') }}</option><option value="song">{{ t('Song') }}</option>
                <option value="other">{{ t('Other') }}</option><option value="standby">{{ t('Standby') }}</option>
              </select>
            </label>
            <label>{{ t('Playback priority') }}
              <select v-model.number="ruleForm.playback_priority">
                <option :value="0">{{ t('P0 · Highest') }}</option><option :value="1">{{ t('P1') }}</option>
                <option :value="2">{{ t('P2') }}</option><option :value="3">{{ t('P3 · Lowest') }}</option>
              </select>
            </label>
          </div>
          <label>{{ t('Required asset tags') }}<input v-model="ruleForm.asset_tags" :placeholder="t('rocket, premium')"></label>
          <label>{{ t('Rule order') }}<input v-model.number="ruleForm.rule_order" type="number"></label>
          <label class="check-label"><input v-model="ruleForm.enabled" type="checkbox">{{ t('Enabled') }}</label>
          <div class="form-actions">
            <button class="primary" type="submit" :disabled="busy">{{ editingRuleId ? t('Save changes') : t('Create rule') }}</button>
            <button type="button" @click="resetRule">{{ t('Reset') }}</button>
          </div>
        </form>
      </div>
    </section>
      </div>
      <aside class="admin-side">
        <section class="panel connection-panel">
          <div class="panel-head"><div><h2>{{ t('Douyin connection') }}</h2><small>{{ t('Live platform event source') }}</small></div><span class="connection-indicator" :class="{ connected: platformStatus.connected }">{{ platformStatus.connected ? t('Connected') : (platformStatus.enabled ? t('Reconnecting') : t('Not configured')) }}</span></div>
          <div class="connection-meta"><span>{{ t('Room') }}</span><b>{{ platformStatus.live_id || t('Set DOUYINLIVE_ROOM_ID') }}</b></div>
          <div class="connection-meta"><span>{{ t('Last message') }}</span><b>{{ platformStatus.last_message_at ? formatTimestamp(platformStatus.last_message_at) : '—' }}</b></div>
          <div v-if="platformStatus.last_error" class="connection-error">{{ platformStatus.last_error }}</div>
        </section>
    <section class="panel event-panel"><div class="panel-head"><div><h2>{{ t('Live event feed') }}</h2><small>{{ t('Normalized events and playback notifications') }}</small></div></div>
      <div v-for="(event, i) in events" :key="i" class="event"><code>{{ event.type }}</code><span>{{ event.type === 'platform_event' ? ((event.user_name || t('Unknown user')) + ': ' + (event.text || event.gift_name || event.event_type)) : (event.item?.title || event.event?.text || event.item?.asset_type || 'System event') }}</span></div>
      <div v-if="!events.length" class="empty">{{ t('Waiting for events') }}</div>
    </section>
    <section class="panel audit-panel">
      <div class="panel-head">
        <div><h2>{{ t('Event audit history') }}</h2><small>{{ t('Persistent event decisions from SQLite') }}</small></div>
        <div class="audit-actions">
          <select v-model="auditDecision" @change="loadAudit">
            <option value="">{{ t('All decisions') }}</option>
            <option value="queued">{{ t('Queued') }}</option>
            <option value="unmatched">{{ t('Unmatched') }}</option>
            <option value="rate_limited">{{ t('Rate limited') }}</option>
            <option value="rejected">{{ t('Rejected') }}</option>
            <option value="duplicate">{{ t('Duplicate') }}</option>
            <option value="ai_error">{{ t('AI error') }}</option>
          </select>
          <button @click="loadAudit">{{ t('Refresh history') }}</button>
        </div>
      </div>
      <p v-if="auditError" class="audit-error">{{ auditError }}</p>
      <div v-for="item in auditEvents" :key="item.id" class="audit-row">
        <div class="audit-main">
          <div class="audit-title"><b>{{ item.event_type }}</b><span class="decision" :class="item.decision">{{ decisionLabel(item.decision) }}</span></div>
          <small>{{ item.platform }} · {{ item.user_name || item.user_id || t('Unknown user') }} · {{ formatTimestamp(item.created_at) }}</small>
          <small v-if="item.reason" class="audit-reason">{{ item.reason }}</small>
          <small v-else-if="item.event_key">{{ t('Event key:') }} {{ item.event_key }}</small>
          <small v-if="item.payload?._ai_decision" class="audit-reason">
            {{ t('AI intent:') }} {{ item.payload._ai_decision.intent }}
            · {{ Math.round(item.payload._ai_decision.confidence * 100) }}%
            <span v-if="item.payload._ai_decision.response_text"> · {{ item.payload._ai_decision.response_text }}</span>
          </small>
        </div>
        <code>#{{ item.id }}</code>
      </div>
      <div v-if="!auditEvents.length && !auditError" class="empty">{{ t('No audit records') }}</div>
    </section>
      </aside>
    </div>
    </div>
    <footer>AvatarLive · Local-first · Pre-produced media playback</footer>
  </main>
</template>
