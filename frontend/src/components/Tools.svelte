<script>
  import { onMount } from 'svelte'
  import { api } from '../lib/api.js'
  import { say } from '../lib/toast.svelte.js'

  // Everything you could check or run in a terminal, drawn from what the server reports (/api/tools).
  let t = $state(null)
  let problem = $state('')
  let busy = $state('')

  async function load() {
    try { t = await api.get('/api/tools'); problem = '' } catch (e) { problem = e.message }
  }
  onMount(load)

  async function run(key, path, body, done) {
    busy = key
    try {
      const r = await api.post(path, body ?? {})
      say(done ? done(r) : 'Done')
      await load()
    } catch (e) { say(e.message) } finally { busy = '' }
  }
  const train = () => run('train', '/api/tools/ranker/train', null,
    (r) => (r.trained ? `Trained on ${r.samples} impressions (${r.active ? 'in use' : 'not used: too close to chance'})` : `Not trained: ${r.why}`))
  const backup = () => run('backup', '/api/tools/backup', null, (r) => `Saved a copy (${r.mb} MB)`)
  const embed = () => run('embed', '/api/tools/embed', null, (r) => `Embedded ${r.embedded}; ${r.pending} still waiting`)
  const search = () => run('search', '/api/tools/discovery/search', null,
    (r) => (r.result === 'fetched' ? `Searched “${r.topic}”: ${r.found} videos kept` : r.result === 'capped' ? 'Today’s topic searches are used up' : r.result === 'idle' ? 'Topic searches are turned off' : 'The search did not work (see the log)'))
  const unblock = (topic) => run('unblock', '/api/tools/topic/unblock', { topic }, () => `“${topic}” can be recommended again`)

  async function copy(text) {
    const cmd = text.split('   (')[0]
    try { await navigator.clipboard.writeText(cmd); say('Copied') } catch { say('Select the command and copy it') }
  }
  const when = (ts) => (ts ? new Date(ts * 1000).toLocaleString() : 'never')
  const pct = (x) => (x == null ? 'n/a' : x.toFixed(3))
</script>

<h2>Status and tools</h2>
<p class="muted">What you could check or run in a terminal, in one place. Everything here is local except “Search a topic now”.</p>
{#if problem}<p class="error">{problem}</p>{/if}
{#if t}
  <details class="panel" open>
    <summary>Learned ranker (Home)</summary>
    <p>
      {t.ranker.impressions} cards logged, {t.ranker.clicks} opened. It starts learning at {t.ranker.needs_impressions} and {t.ranker.needs_clicks}.
      {#if t.ranker.trained}
        Trained {when(t.ranker.trained_at)} on {t.ranker.samples}; held-out accuracy (AUC) {pct(t.ranker.auc)};
        <b>{t.ranker.active ? 'in use' : 'not in use (too close to chance)'}</b>.
      {:else}No model yet: Home uses the hand-weighted formula.{/if}
    </p>
    {#if t.ranker.importance && Object.keys(t.ranker.importance).length}
      <p class="muted small">Relies on most: {Object.keys(t.ranker.importance).join(', ')}</p>
    {/if}
    <button class="btn" onclick={train} disabled={busy === 'train'}>{busy === 'train' ? 'Training…' : 'Train now'}</button>
  </details>

  <details class="panel">
    <summary>Branching out (topic searches)</summary>
    <p>{t.discovery.used_24h} of {t.discovery.cap} topic searches used in the last 24 hours; {t.discovery.videos} videos found so far.</p>
    <button class="btn" onclick={search} disabled={busy === 'search'}>{busy === 'search' ? 'Searching…' : 'Search a topic now'}</button>
    {#if t.discovery.blocked.length}
      <h4>Topics you blocked</h4>
      <ul class="plain">
        {#each t.discovery.blocked as b}<li>{b} <button class="link-btn" onclick={() => unblock(b)}>Allow again</button></li>{/each}
      </ul>
    {/if}
    {#if t.discovery.topics.length}
      <h4>Recently searched</h4>
      <table class="mini">
        <thead><tr><th>Topic</th><th>Kind</th><th>Found</th><th>Shown</th><th>Opened</th><th>Searched</th></tr></thead>
        <tbody>
          {#each t.discovery.topics as r}
            <tr><td>{r.topic}</td><td>{{ near: 'near', chosen: 'picked' }[r.kind] ?? 'far'}</td><td>{r.found}</td><td>{r.shown}</td><td>{r.opened}</td><td>{when(r.searched)}</td></tr>
          {/each}
        </tbody>
      </table>
    {/if}
  </details>

  <details class="panel">
    <summary>Imported history (details being filled in)</summary>
    <p>
      {t.backfill.waiting.toLocaleString()} waiting (+ {t.backfill.waiting_later.toLocaleString()} to retry later); {t.backfill.done.toLocaleString()} done;
      {t.backfill.gone.toLocaleString()} private, deleted or given up. {t.backfill.used_last_day} of {t.backfill.daily_cap} fetched in the last 24 hours.
    </p>
  </details>

  <details class="panel">
    <summary>Similar-to-what-you-watch (embeddings)</summary>
    {#if t.embeddings.error}<p class="error">{t.embeddings.error}</p>{:else}
      <p>Model {t.embeddings.model} on {t.embeddings.device}. {t.embeddings.done.toLocaleString()} videos embedded, {t.embeddings.pending.toLocaleString()} waiting.</p>
      <button class="btn" onclick={embed} disabled={busy === 'embed' || !t.embeddings.pending}>{busy === 'embed' ? 'Working…' : 'Embed 256 now'}</button>
    {/if}
  </details>

  <details class="panel">
    <summary>Backups</summary>
    <p>Saved copies of your database go to <code>{t.backups.dir}</code>; the newest {t.backups.keep} are kept.</p>
    <button class="btn" onclick={backup} disabled={busy === 'backup'}>{busy === 'backup' ? 'Saving…' : 'Back up now'}</button>
    {#if t.backups.items.length}
      <ul class="plain">{#each t.backups.items as b}<li>{b.name} <span class="muted">{b.mb} MB · {when(b.at)}</span></li>{/each}</ul>
    {:else}<p class="muted">No backups yet.</p>{/if}
  </details>

  <details class="panel">
    <summary>Outside connections (privacy)</summary>
    <p>
      {t.privacy.violations ? `${t.privacy.violations} host(s) NOT on the allowlist` : 'Every outside host contacted is on the allowlist'}
      (mode: {t.privacy.mode}). Recorded by this running server:
    </p>
    <pre>{t.privacy.report}</pre>
  </details>

  <details class="panel">
    <summary>Versions</summary>
    <p>newtube {t.versions.newtube} · yt-dlp {t.versions.yt_dlp} · scikit-learn {t.versions.scikit_learn} · python {t.versions.python}</p>
    <p class="muted small">When videos stop loading, update yt-dlp (see the command below) and restart newtube.</p>
  </details>

  <details class="panel">
    <summary>Terminal commands</summary>
    <p class="muted small">Run these in the newtube folder on the computer that runs it. Click a command to copy it.</p>
    <ul class="cmds">
      {#each t.commands as [what, cmd]}
        <li><span>{what}</span><button class="cmd" onclick={() => copy(cmd)} title="Copy"><code>{cmd}</code></button></li>
      {/each}
    </ul>
  </details>
{:else if !problem}
  <p class="muted">Loading…</p>
{/if}

<style>
  .panel { margin: var(--space-4) 0; }
  summary { cursor: pointer; font-weight: 600; padding: var(--space-2) 0; }
  h4 { margin: var(--space-4) 0 var(--space-2); font-size: 14px; }
  .plain { list-style: none; padding: 0; display: flex; flex-direction: column; gap: 6px; }
  .mini { border-collapse: collapse; font-size: 13px; width: 100%; }
  .mini th, .mini td { text-align: left; padding: 4px 10px 4px 0; border-bottom: 1px solid var(--border, #333); }
  pre { overflow-x: auto; font-size: 12px; background: var(--bg-elev); padding: 10px; border-radius: 6px; }
  .cmds { list-style: none; padding: 0; display: flex; flex-direction: column; gap: var(--space-4); }
  .cmds li { display: flex; flex-direction: column; gap: 4px; }
  .cmd { text-align: left; background: var(--bg-elev); border: 0; border-radius: 6px; padding: 8px 10px; color: inherit; cursor: pointer; overflow-x: auto; }
  .small { font-size: 13px; }
</style>
