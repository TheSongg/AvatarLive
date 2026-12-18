<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'

const api = import.meta.env.VITE_API_URL || 'http://localhost:8000'
const assets = ref<any[]>([])
const state = ref<any>({ status: 'connecting', queue: [], history: [] })
const events = ref<any[]>([])
const error = ref('')
const online = ref(false)
const busy = ref(false)
const scanReport = ref<any>(null)

async function refresh() {
  try {
    const [a, s] = await Promise.all([
      fetch(api + '/api/assets').then(r => r.json()),
      fetch(api + '/api/playback').then(r => r.json())
    ])
    assets.value = a
    state.value = s
    online.value = true
    error.value = ''
  } catch {
    online.value = false
    error.value = 'Backend unavailable. Check API URL and backend status.'
  }
}
async function action(path: string, method = 'POST') {
  if (busy.value) return
  busy.value = true
  try {
    const r = await fetch(api + path, { method })
    if (!r.ok) {
      const body = await r.json().catch(() => ({}))
      throw new Error(body.detail || body.message || 'Playback action failed')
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
    if (!r.ok) throw new Error(body.detail || 'Media scan failed')
    scanReport.value = body
    await refresh()
  } catch (e: any) {
    error.value = e.message
  } finally {
    busy.value = false
  }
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
      events.value.unshift(item)
      events.value = events.value.slice(0, 30)
      if (['playback_started', 'playback_finished', 'playback_interrupted', 'playback_skipped', 'queue_updated', 'queue_cleared', 'playback_paused', 'playback_resumed'].includes(item.type)) refresh()
    }
  } catch { /* polling remains available */ }
})
onUnmounted(() => { window.clearInterval(poll); socket?.close() })
</script>

<template>
  <main class="shell">
    <header class="top">
      <div><div class="eyebrow">LIVE OPERATIONS</div><h1>AvatarLive</h1><p>AI-powered digital human live streaming automation</p></div>
      <div class="status" :class="{ online }"><i></i>{{ online ? 'Backend connected' : 'Disconnected' }}</div>
    </header>
    <div class="notice"><strong>Pre-produced media only.</strong> This release plays existing digital-human video files. It does not generate video in real time.</div>
    <p v-if="error" class="error">{{ error }}</p>
    <p v-if="state.last_error" class="error">Player error: {{ state.last_error }}</p>
    <section class="stats">
      <article><span>Playback</span><b>{{ state.status || '—' }}</b></article>
      <article><span>Player engine</span><b>{{ state.engine === 'obs' ? 'OBS' : 'Simulation' }}</b></article>
      <article><span>Media assets</span><b>{{ assets.length }}</b></article>
      <article><span>Queued items</span><b>{{ state.queue?.length || 0 }}</b></article>
      <article><span>Recent events</span><b>{{ events.length }}</b></article>
    </section>
    <section class="columns">
      <article class="panel">
        <div class="panel-head"><div><h2>Now playing</h2><small>Current playback state</small></div><button @click="refresh">Refresh</button></div>
        <div v-if="state.current" class="current"><span class="pulse"></span><div><b>{{ state.current.title }}</b><small>{{ state.current.asset_type }} · priority {{ state.current.priority }}</small></div></div>
        <div v-else class="empty">No active clip</div>
        <div class="controls">
          <button :disabled="busy || !state.current || state.paused" @click="action('/api/playback/pause')">Pause</button>
          <button :disabled="busy || !state.paused" @click="action('/api/playback/resume')">Resume</button>
          <button :disabled="busy || !state.current" @click="action('/api/playback/skip')">Skip current</button>
          <button :disabled="busy || !state.queue?.length" @click="action('/api/playback/queue', 'DELETE')">Clear queue</button>
          <button :disabled="busy || !state.can_retry" @click="action('/api/playback/retry')">Retry failed</button>
        </div>
        <h3>Playback queue</h3>
        <div v-for="(item, i) in state.queue || []" :key="item.id" class="list-row"><span class="number">{{ i + 1 }}</span><div><b>{{ item.title }}</b><small>{{ item.asset_type }} · P{{ item.priority }}</small></div></div>
        <div v-if="!state.queue?.length" class="empty">Queue is empty</div>
      </article>
      <article class="panel">
        <div class="panel-head"><div><h2>Media library</h2><small>Pre-produced digital-human clips</small></div><button class="primary" @click="scan">Scan media</button></div>
        <div v-if="scanReport" class="scan-report">Scan complete: {{ scanReport.scanned }} checked · {{ scanReport.indexed }} added · {{ scanReport.skipped?.length || 0 }} invalid</div>
        <div v-if="scanReport?.skipped?.length" class="scan-errors"><div v-for="failure in scanReport.skipped" :key="failure.path">{{ failure.path }} — {{ failure.reason }}</div></div>
        <div v-for="(items, type) in grouped" :key="type">
          <h3 class="group-title">{{ type }} <span>{{ items.length }}</span></h3>
          <div v-for="asset in items" :key="asset.id" class="list-row">
            <div class="asset-icon">▶</div><div class="grow"><b>{{ asset.title }}</b><small>{{ asset.path }}</small><small>{{ asset.width || '—' }}×{{ asset.height || '—' }} · {{ asset.fps || '—' }} fps · {{ asset.duration ? Math.round(asset.duration) + 's' : 'duration unknown' }} · {{ asset.video_codec || 'codec unknown' }} · {{ asset.audio_codec ? 'audio: ' + asset.audio_codec : 'no audio stream' }}</small></div>
            <button @click="enqueue(asset.id)">Queue</button>
          </div>
        </div>
        <div v-if="!assets.length" class="empty">No media indexed. Put files in the media folders, then scan.</div>
      </article>
    </section>
    <section class="panel event-panel"><div class="panel-head"><div><h2>Live event feed</h2><small>Normalized events and playback notifications</small></div></div>
      <div v-for="(event, i) in events" :key="i" class="event"><code>{{ event.type }}</code><span>{{ event.item?.title || event.event?.text || event.item?.asset_type || 'System event' }}</span></div>
      <div v-if="!events.length" class="empty">Waiting for events</div>
    </section>
    <footer>AvatarLive · Local-first · Pre-produced media playback</footer>
  </main>
</template>
