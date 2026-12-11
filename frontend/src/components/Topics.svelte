<script>
  import { onMount } from 'svelte'
  import { api } from '../lib/api.js'
  import { say } from '../lib/toast.svelte.js'

  // The subjects you want Home to branch out into. Saved the moment you change them; no request to YouTube is made by saving.
  let data = $state(null)
  let draft = $state('')
  let problem = $state('')
  let busy = $state(false)

  onMount(async () => {
    try { data = await api.get('/api/topics') } catch (e) { problem = e.message }
  })

  async function save(chosen) {
    busy = true; problem = ''
    try { data = await api.put('/api/topics', { chosen }) } catch (e) { problem = e.message; say(e.message) } finally { busy = false }
  }
  const has = (t) => data.chosen.includes(t)
  const toggle = (t) => save(has(t) ? data.chosen.filter((x) => x !== t) : [...data.chosen, t])
  function add(e) {
    e.preventDefault()
    const t = draft.trim().toLowerCase().replace(/\s+/g, ' ')
    if (!t) return
    draft = ''
    if (!has(t)) save([...data.chosen, t])
  }
</script>

<h2>Topics to explore</h2>
<p class="muted">
  Pick subjects you want Home to branch out into. About half of the day's topic searches go to your topics (each time with a
  different angle, so you get new videos), their videos get a bonus in Home's ranking and a bigger share of the page, and the
  learned ranker sees which of them you open. Topics you do not pick are still explored at random.
</p>
{#if problem}<p class="error">{problem}</p>{/if}
{#if data}
  <div class="chips mine" role="group" aria-label="Your topics">
    {#each data.chosen as t}
      <button class="chip active" onclick={() => toggle(t)} title="Remove" disabled={busy}>{t} ✕</button>
    {:else}
      <span class="muted">No topics picked yet.</span>
    {/each}
  </div>
  <form class="add" onsubmit={add}>
    <input class="input" placeholder="Add your own topic, e.g. sourdough" bind:value={draft} maxlength="40" aria-label="Add a topic" />
    <button class="btn" disabled={busy || !draft.trim()}>Add</button>
  </form>
  <details class="panel">
    <summary>Browse {data.suggested.length} suggestions</summary>
    <div class="chips browse">
      {#each data.suggested as t}
        <button class="chip" class:active={has(t)} onclick={() => toggle(t)} disabled={busy} aria-pressed={has(t)}>{t}</button>
      {/each}
    </div>
  </details>
  {#if data.blocked.length}
    <p class="muted small">Topics you said “not interested” in are never explored: {data.blocked.join(', ')} (you can allow them again under Status and tools, or by picking them here).</p>
  {/if}
{/if}

<style>
  .mine { margin: var(--space-4) 0; }
  .add { display: flex; gap: var(--space-3); margin: var(--space-4) 0; }
  .add .input { flex: 1; max-width: 360px; }
  .browse { margin-top: var(--space-3); }
  .small { font-size: 13px; }
</style>
