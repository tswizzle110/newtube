<script>
  import { onMount } from 'svelte'
  import { api } from '../lib/api.js'
  import { uid, trackEvent } from '../lib/tracker.js'
  import { nearEnd } from '../lib/scroll.js'
  import VideoCard from '../components/VideoCard.svelte'

  const PAGE = 48                 // cards shown at first; more appear as you scroll (the whole ranked list is already loaded)
  let videos = $state([])
  let topic = $state('')           // the topic chip chosen ('' = all)
  let shown = $state(PAGE)
  let loading = $state(true)
  let error = $state('')
  let requestId = $state(uid())   // groups the cards of one ranking; a refresh starts a new one

  async function load(refresh = false) {
    loading = true; error = ''
    try {
      if (refresh) { requestId = uid(); trackEvent('feed_refresh', { payload: { surface: 'for_you' } }) }
      videos = await api.get('/api/recommendations?limit=240' + (refresh ? `&seed=${Math.floor(Math.random() * 1e9)}` : ''))
      shown = PAGE
      if (topic && !videos.some((v) => v.category === topic)) topic = ''
    } catch (e) {
      error = e.message
    } finally {
      loading = false
    }
  }
  // Cards whose date or channel is not known yet (the server fills them in slowly, in the background): look again a few
  // times, quietly, and only swap in the details (the order and anything you dismissed stay as they are).
  let polls = 0
  async function fillGaps() {
    const missing = videos.slice(0, shown).filter((v) => !v.published_at || !v.channel_title)
    if (!missing.length || polls >= 6) return
    polls++
    setTimeout(async () => {
      try {
        const fresh = new Map((await api.get('/api/recommendations?limit=240')).map((v) => [v.id, v]))
        videos = videos.map((v) => (!v.published_at || !v.channel_title) && fresh.has(v.id)
          ? { ...v, published_at: fresh.get(v.id).published_at, channel_title: fresh.get(v.id).channel_title, channel_id: fresh.get(v.id).channel_id } : v)
      } catch {}
      fillGaps()
    }, 20000 + polls * 10000)
  }
  onMount(() => { document.title = 'newtube'; load().then(fillGaps) })

  // Topic chips: the categories YouTube gave the recommended videos (known once a video's details have been stored).
  const topics = $derived.by(() => {
    const n = new Map()
    for (const v of videos) if (v.category) n.set(v.category, (n.get(v.category) ?? 0) + 1)
    return [...n].filter(([, c]) => c >= 2).sort((a, b) => b[1] - a[1]).slice(0, 8).map(([name]) => name)
  })
  const filtered = $derived(topic ? videos.filter((v) => v.category === topic) : videos)

  // "Mark as watched" (on a half-watched video): finished without watching the rest; it leaves the page.
  async function markWatched(v) {
    try {
      await api.post(`/api/continue/${v.id}/done`)
      videos = videos.filter((x) => x.id !== v.id)
    } catch (e) {
      error = e.message
    }
  }

  // "Not interested" / "Never this channel": remember it (locally) and drop the card straight away.
  function dismiss(v, type) {
    if (type === 'dont_recommend_topic') {
      trackEvent(type, { video_id: v.id, payload: { topic: v.topic } })
      videos = videos.filter((x) => x.topic !== v.topic)
      return
    }
    trackEvent(type, { video_id: v.id, channel_id: v.channel_id || undefined })
    videos = type === 'dont_recommend_channel' && v.channel_id
      ? videos.filter((x) => x.channel_id !== v.channel_id)
      : videos.filter((x) => x.id !== v.id)
  }
</script>

<div class="page">
  <div class="page-head">
    <h1>Home</h1>
    <span class="spacer"></span>
    <button class="btn" onclick={() => load(true)} disabled={loading}>Refresh</button>
  </div>
  {#if error}<p class="error">{error}</p>{/if}
  {#if !loading && !videos.length && !error}
    <p class="empty">Nothing to recommend yet. <a href="/channels" class="link">Add some channels</a> and let their latest videos arrive.</p>
  {/if}
  {#if topics.length > 1}
    <div class="chips topics" role="group" aria-label="Topics">
      <button class="chip" class:active={!topic} onclick={() => { topic = ''; shown = PAGE }}>All</button>
      {#each topics as c}<button class="chip" class:active={topic === c} onclick={() => { topic = c; shown = PAGE }}>{c}</button>{/each}
    </div>
  {/if}
  <div class="grid">
    {#each filtered.slice(0, shown) as v, i (v.id)}
      <VideoCard video={v} surface="for_you" position={i} {requestId} why={v.why} ondismiss={(type) => dismiss(v, type)}
                 note={v.topic ? `Exploring: ${v.topic}` : ''}
                 onremove={v.resume_position && !v.completed ? () => markWatched(v) : null} removeLabel="Mark as watched" />
    {/each}
  </div>
  {#if filtered.length > shown}<div use:nearEnd={() => (shown += PAGE)}></div>{/if}
  {#if loading}<p class="muted">Loading…</p>{/if}
</div>

<style>
  .topics { margin: 0 0 var(--space-5); }
</style>
