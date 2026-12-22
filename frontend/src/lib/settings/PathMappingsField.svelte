<script lang="ts">
	import type { PathMapping } from '#lib/api/settings.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { Plus, Trash2 } from '@lucide/svelte';

	let {
		id,
		label,
		help,
		rows = $bindable([]),
		error
	}: {
		id: string;
		label: string;
		help?: string;
		rows?: PathMapping[];
		error?: string;
	} = $props();

	const inputClass =
		'min-w-0 rounded-md border border-border bg-surface px-3 py-1.5 font-mono text-sm';
</script>

<fieldset class="grid gap-2" aria-describedby={help || error ? `${id}-hint` : undefined}>
	<legend class="text-sm font-medium">{label}</legend>
	{#if rows.length === 0}
		<p class="text-sm text-fg-muted">{t('settings.paths.empty')}</p>
	{:else}
		<div class="hidden grid-cols-[1fr_1fr_auto] gap-2 text-xs text-fg-muted sm:grid">
			<span>{t('settings.paths.remote')}</span>
			<span>{t('settings.paths.local')}</span>
			<span class="w-9"></span>
		</div>
		{#each rows as row, index (index)}
			<div class="grid gap-2 sm:grid-cols-[1fr_1fr_auto]">
				<input
					bind:value={row.remote}
					aria-label={`${t('settings.paths.remote')} ${index + 1}`}
					placeholder="/downloads"
					spellcheck="false"
					class={inputClass}
				/>
				<input
					bind:value={row.local}
					aria-label={`${t('settings.paths.local')} ${index + 1}`}
					placeholder="/data/downloads/torrents"
					spellcheck="false"
					class={inputClass}
				/>
				<button
					type="button"
					onclick={() => rows.splice(index, 1)}
					title={t('settings.paths.removeRow')}
					aria-label={`${t('settings.paths.removeRow')} ${index + 1}`}
					class="justify-self-start rounded-md border border-border p-2 text-fg-muted hover:bg-surface-sunken hover:text-danger"
				>
					<Trash2 class="size-4" aria-hidden="true" />
				</button>
			</div>
		{/each}
	{/if}
	<button
		type="button"
		onclick={() => rows.push({ remote: '', local: '' })}
		class="flex items-center gap-1 justify-self-start rounded-md border border-border px-3 py-1.5 text-sm text-fg-muted hover:bg-surface-sunken hover:text-fg"
	>
		<Plus class="size-4" aria-hidden="true" />
		{t('settings.paths.add')}
	</button>
	<div id={`${id}-hint`} class="grid gap-0.5 text-sm">
		{#if error}
			<p class="text-danger">{error}</p>
		{/if}
		{#if help}
			<p class="text-fg-muted">{help}</p>
		{/if}
	</div>
</fieldset>
