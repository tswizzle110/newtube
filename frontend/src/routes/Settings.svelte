<script>
  import { onMount } from 'svelte'
  import { api } from '../lib/api.js'
  import { COLORS } from '../lib/sponsorblock.js'
  import { nav, setStartPage } from '../lib/nav.svelte.js'
  import AppSettings from '../components/AppSettings.svelte'
  import Tools from '../components/Tools.svelte'
  import Topics from '../components/Topics.svelte'
  import { prefs, setAutoplay } from '../lib/prefs.svelte.js'

  const ACTIONS = [['auto', 'Skip automatically'], ['button', 'Show skip button'], ['mark', 'Only mark on the bar'], ['ignore', 'Ignore']]
  let s = $state(null)
  let pb = $state(null)   // playback preferences
  let status = $state('')
  let error = $state('')
  let timer

  onMount(async () => {
    document.title = 'Settings · newtube'
    try {
      s = await api.get('/api/settings/sponsorblock')
      pb = await api.get('/api/settings/playback')
    } catch (e) { error = e.message }
  })

  async function save() {
    error = ''
    try {
      const saved = await api.put('/api/settings/sponsorblock', {
        categories: s.categories, min_length: Number(s.min_length), show_toast: s.show_toast,
        contribute: s.contribute, channels: s.channels,
      })
      s = { ...s, ...saved }
      status = 'Saved'
      clearTimeout(timer); timer = setTimeout(() => (status = ''), 1500)
    } catch (e) {
      error = e.message
    }
  }
  const CODEC_LABELS = { auto: 'Automatic (best quality available)', avc1: 'H.264 (most compatible, up to 1080p)',
    vp9: 'VP9 (up to 4K)', av1: 'AV1 (up to 4K, needs a recent browser/GPU)' }
  async function savePlayback() {
    error = ''
    try {
      const saved = await api.put('/api/settings/playback', { codec: pb.codec, max_height: Number(pb.max_height) })
      pb = { ...pb, ...saved }
      status = 'Saved'
      clearTimeout(timer); timer = setTimeout(() => (status = ''), 1500)
    } catch (e) {
      error = e.message
    }
  }
  function removeChannel(id) { delete s.channels[id]; save() }
</script>

<div class="page narrow">
  <div class="page-head"><h1>Settings</h1></div>
  {#if error}<p class="error">{error}</p>{/if}
  <h2>Start page</h2>
  <p class="muted">What newtube shows when you open it. Remembered by this browser only.</p>
  <div class="row">
    <label>Open newtube on
      <select value={nav.startPage} onchange={(e) => setStartPage(e.target.value)} aria-label="Open newtube on">
        <option value="home">Home</option>
        <option value="subscriptions">Subscriptions</option>
      </select>
    </label>
  </div>

  {#if pb}
    <h2>Playback <span class="status muted">{status}</span></h2>
    <div class="row">
      <label><input type="checkbox" checked={prefs.autoplay} onchange={(e) => setAutoplay(e.target.checked)} /> Autoplay: when a video ends and nothing is queued and it is not in a playlist, go on to the first unwatched video in Up next. (The queue and playlists always carry on.) Remembered by this browser.</label>
    </div>
    <p class="muted">
      Above 1080p YouTube only offers VP9 and AV1, which take more computer power to decode than H.264.
      If 1440p/4K stutters, limit the resolution or choose H.264. Takes effect the next time you open a video.
    </p>
    <div class="row">
      <label>Video codec
        <select bind:value={pb.codec} onchange={savePlayback}>
          {#each pb.codecs as c}<option value={c}>{CODEC_LABELS[c] ?? c}</option>{/each}
        </select>
      </label>
    </div>
    <div class="row">
      <label>Highest resolution
        <select bind:value={pb.max_height} onchange={savePlayback}>
          {#each pb.max_heights as h}<option value={h}>{h === 0 ? 'No limit (up to 4K)' : h + 'p'}</option>{/each}
        </select>
      </label>
    </div>
  {/if}

  {#if s}
    <h2>SponsorBlock <span class="status muted">{status}</span></h2>
    <p class="muted">
      Community-submitted segments (sponsors, intros, ...). Looking them up is private: the server asks
      SponsorBlock about a 4-character code that matches many videos, and picks yours out locally.
    </p>
    <table class="cats">
      <tbody>
        {#each s.category_order as c}
          <tr>
            <td><i style:background={COLORS[c]}></i>{s.category_labels[c]}</td>
            <td>
              <select bind:value={s.categories[c]} onchange={save}>
                {#each ACTIONS as [k, label]}<option value={k}>{label}</option>{/each}
              </select>
            </td>
          </tr>
        {/each}
      </tbody>
    </table>

    <div class="row">
      <label>Ignore segments shorter than
        <input class="input num" type="number" min="0" max="60" step="0.5" bind:value={s.min_length} onchange={save} /> seconds
      </label>
    </div>
    <div class="row">
      <label><input type="checkbox" bind:checked={s.show_toast} onchange={save} /> Show a “Skipped …” message with Undo</label>
    </div>

    <h3>Contributing</h3>
    <div class="row">
      <label><input type="checkbox" bind:checked={s.contribute} onchange={save} /> Allow submitting segments and voting</label>
    </div>
    <p class="warn">
      Submitting a segment or voting <b>tells SponsorBlock's server which video you mean</b>
      (reading does not). It uses a random ID stored on this server, not tied to any account. Off by default.
    </p>

    {#if Object.keys(s.channels).length}
      <h3>Channel overrides</h3>
      <ul class="over">
        {#each Object.entries(s.channels) as [id, per]}
          <li>
            <a href={`/channel/${id}`}>{id}</a>
            <span class="muted">{Object.entries(per).map(([c, a]) => `${s.category_labels[c]}: ${a}`).join(', ')}</span>
            <button class="btn" onclick={() => removeChannel(id)}>Remove</button>
          </li>
        {/each}
      </ul>
    {/if}
  {:else if !error}
    <p class="muted">Loading…</p>
  {/if}

  <Topics />
  <AppSettings />
  <Tools />
</div>

<style>
  h2 { margin-top: var(--space-7); }
  h3 { margin: 28px 0 8px; font-size: 15px; }
  .status { font-size: 13px; font-weight: 400; margin-left: 10px; }
  .cats { border-spacing: 0 var(--space-3); } .cats td { padding-right: 24px; }
  i { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 8px; }
  .row { margin: var(--space-4) 0; } .num { width: 70px; padding: 4px 8px; }
  .warn { background: var(--bg-elev); border-left: 4px solid var(--danger); padding: 10px 14px; border-radius: 6px; }
  .over { list-style: none; padding: 0; display: flex; flex-direction: column; gap: 8px; }
  .over li { display: flex; gap: 14px; align-items: center; } .over .muted { flex: 1; font-size: 13px; }
</style>
