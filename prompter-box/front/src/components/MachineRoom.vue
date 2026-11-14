<script setup lang="ts">
import {onMounted, onUnmounted, ref} from 'vue';
import {api} from '../composables/useBoothApi';

interface Engine {
    name: string;
    installed: boolean;
    version: string | null;
    commit: string | null;
    modified: boolean | null;
    upstream_url: string;
    state: string;
    message: string;
    update: {state: string; version?: string | null; commit?: string; checked_at?: string; error?: string};
}
interface Nameplates {
    machines: Record<'face' | 'stage', Engine>;
    checking: boolean;
    face_log: string;
}
const names = ref<Nameplates | null>(null);
const error = ref('');
const checking = ref(false);
const starting = ref(false);
let timer: ReturnType<typeof setTimeout> | undefined;
let disposed = false;
let polling = false;

const updateWords: Record<string, string> = {
    unchecked: 'Updates not checked', unknown: 'Update status unknown', current: 'Matches upstream',
    available: 'Update available', ahead: 'Installed revision is ahead of upstream',
    diverged: 'Installed and upstream revisions have diverged — review required',
};
async function poll() {
    if (polling || disposed) return;
    polling = true;
    try {
        const reply = await api<Nameplates>('/api/machines');
        if (disposed) return;
        names.value = reply;
        checking.value = reply.checking;
        error.value = '';
    } catch (e) {
        if (!disposed) error.value = e instanceof Error ? e.message : 'The machine nameplates could not be read.';
    } finally {
        polling = false;
        if (!disposed) {
            if (timer) clearTimeout(timer);
            timer = setTimeout(poll, 5000);
        }
    }
}
async function startFace() {
    starting.value = true;
    try {
        await api('/api/machines/start-face', {});
        if (timer) clearTimeout(timer);
        await poll();
    } catch (e) {
        error.value = e instanceof Error ? e.message : 'The Face Shop could not be started.';
    } finally {
        starting.value = false;
    }
}
async function checkUpdates() {
    checking.value = true;
    try {
        await api('/api/machines/check-updates', {});
        if (timer) clearTimeout(timer);
        await poll();
    } catch (e) {
        checking.value = false;
        error.value = e instanceof Error ? e.message : 'The update check could not start.';
    }
}
onMounted(startFace); // Opening again also recovers a service that stopped after the booth started.
onUnmounted(() => {
    disposed = true;
    if (timer) clearTimeout(timer);
});
</script>

<template>
  <details class="machine-room">
    <summary>
      Machines &amp; versions
      <span v-if="names" class="machine-summary">· Face {{ names.machines.face.state }} · Stage {{ names.machines.stage.state }}</span>
    </summary>
    <p v-if="error" class="machine-error" role="alert">{{ error }}</p>
    <template v-if="names">
      <div class="machine-plates">
        <article v-for="(engine, key) in names.machines" :key="key" :data-machine="key">
          <h3>{{ key === 'face' ? 'Face Shop' : 'Stage' }} <small>· {{ engine.name }}</small></h3>
          <p class="machine-version">Installed: {{ engine.version || 'version unknown' }}
            <code v-if="engine.commit">{{ engine.commit.slice(0, 7) }}</code>
            <span v-if="engine.modified">· locally modified — review before updating</span>
            <span v-if="engine.modified === null">· local changes unknown</span>
          </p>
          <p><b>{{ engine.installed ? engine.state : 'missing' }}</b> · {{ engine.message }}</p>
          <p>{{ updateWords[engine.update.state] || 'Update status unknown' }}
            <template v-if="engine.update.version">· upstream {{ engine.update.version }}</template>
            <code v-if="engine.update.commit">{{ engine.update.commit.slice(0, 7) }}</code>
          </p>
          <p v-if="engine.update.error" class="machine-error">{{ engine.update.error }}</p>
          <p v-if="engine.update.checked_at" class="machine-checked">Checked {{ new Date(engine.update.checked_at).toLocaleString() }}</p>
          <a :href="engine.upstream_url" target="_blank" rel="noopener noreferrer">Upstream project &amp; changes ↗</a>
        </article>
      </div>
      <p class="note">Stage starts Wan2GP for each take; opening its full interface holds the GPU. Update checks compare installed code with upstream's current branch. Installing an engine update needs a compatibility review.</p>
      <p class="note">Closing the last Workshop window stops its machines and cancels unfinished takes. Refreshing or minimizing keeps them running.</p>
      <div class="machine-actions">
        <button :disabled="checking" @click="checkUpdates">{{ checking ? 'Checking upstream…' : 'Check for updates' }}</button>
        <button v-if="names.machines.face.state !== 'ready'" :disabled="starting || ['starting', 'waiting'].includes(names.machines.face.state)" @click="startFace">{{ starting || ['starting', 'waiting'].includes(names.machines.face.state) ? 'Waiting for Face Shop…' : 'Start Face Shop' }}</button>
      </div>
      <p v-if="['failed', 'waiting', 'unreachable'].includes(names.machines.face.state)" class="note">Startup log: <code>{{ names.face_log }}</code></p>
    </template>
    <p v-else-if="!error">Reading the machine nameplates…</p>
    <button v-else :disabled="starting" @click="startFace">Retry connection</button>
  </details>
</template>

<style scoped>
.machine-room { position: absolute; top: calc(100% + 4px); right: 0; z-index: 8; max-width: 100%; font: 13px var(--typed); }
.machine-room[open] { width: 850px; box-sizing: border-box; padding: 16px; border: 1px solid var(--drape-edge); border-radius: 3px; background: var(--page); box-shadow: 0 8px 24px #0003; max-height: 70vh; overflow: auto; }
summary { cursor: pointer; color: var(--ink); font-size: 11px; letter-spacing: normal; }
.machine-summary, small, .machine-checked { color: var(--dim); }
.machine-plates { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 300px), 1fr)); gap: 20px; margin-top: 16px; }
h3 { margin: 0 0 10px; font-size: 15px; }
p { line-height: 1.6; margin: 6px 0; }
code { font-size: 12px; overflow-wrap: anywhere; margin-left: 5px; }
a { color: var(--ink); }
.machine-error { color: var(--cue-red); }
.machine-actions { display: flex; gap: 10px; flex-wrap: wrap; margin-top: 12px; }
button { padding: 8px 12px; cursor: pointer; font: 12px var(--typed); color: var(--ink); background: transparent; border: 1px solid var(--drape-edge); border-radius: 2px; }
button:hover { border-color: var(--ink); }
button:disabled { opacity: .6; cursor: wait; }
button:focus-visible, summary:focus-visible { outline: 2px solid var(--ink); outline-offset: 3px; }
</style>
