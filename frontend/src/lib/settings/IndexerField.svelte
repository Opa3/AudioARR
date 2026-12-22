<script lang="ts">
	import { ApiError } from '#lib/api/client.ts';
	import {
		listProwlarrIndexers,
		type IndexerChoice,
		type SectionChanges
	} from '#lib/api/settings.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { RefreshCw } from '@lucide/svelte';
	import { untrack } from 'svelte';

	let {
		id,
		label,
		help,
		value = $bindable(''),
		request,
		ready,
		refresh,
		error
	}: {
		id: string;
		label: string;
		help?: string;
		value?: string;
		/** Current form values, so entries can be listed before the connection is saved. */
		request: () => SectionChanges;
		/** Address and API key are there, so asking Prowlarr makes sense. */
		ready: boolean;
		/** Changing this number lists the entries again (after a successful test). */
		refresh: number;
		error?: string;
	} = $props();

	let choices = $state<IndexerChoice[] | null>(null);
	let problem = $state('');
	let loading = $state(false);

	async function load(): Promise<void> {
		loading = true;
		problem = '';
		try {
			const result = await listProwlarrIndexers(request());
			choices = result.ok ? result.indexers : null;
			if (!result.ok) {
				problem = result.missing.length
					? t('settings.prowlarr.indexersNeedConnection')
					: result.message;
			} else if (result.indexers.length === 0) {
				problem = t('settings.prowlarr.noMam');
			}
		} catch (cause) {
			choices = null;
			problem =
				cause instanceof ApiError && cause.status !== null
					? t('error.http', { status: cause.status })
					: t('error.network');
		} finally {
			loading = false;
		}
	}

	$effect(() => {
		// Runs once at the start and again whenever `refresh` changes, not on every keystroke.
		void refresh;
		if (untrack(() => ready)) void load();
	});

	const selected = $derived(choices?.find((indexer) => indexer.id === value));
	const unknownStored = $derived(value !== '' && choices !== null && selected === undefined);
	const automatic = $derived(
		choices && choices.length > 0
			? t('settings.prowlarr.automatic', { name: choices[0].name })
			: t('settings.prowlarr.automaticNone')
	);
</script>

<div class="grid gap-1">
	<label for={id} class="text-sm font-medium">{label}</label>
	<div class="flex gap-2">
		<select
			{id}
			bind:value
			aria-invalid={error ? 'true' : undefined}
			aria-describedby={`${id}-hint`}
			class={[
				'min-w-0 flex-1 rounded-md border bg-surface px-3 py-1.5 text-sm disabled:opacity-50',
				error ? 'border-danger' : 'border-border'
			]}
		>
			<option value="">{automatic}</option>
			{#each choices ?? [] as indexer (indexer.id)}
				<option value={indexer.id}>
					{indexer.name} ({t('settings.prowlarr.priority', { priority: indexer.priority })})
				</option>
			{/each}
			{#if value !== '' && selected === undefined}
				<option {value}>{t('settings.prowlarr.storedIndexer', { id: value })}</option>
			{/if}
		</select>
		<button
			type="button"
			onclick={load}
			disabled={loading}
			title={t('settings.prowlarr.loadIndexers')}
			class="flex items-center gap-1 rounded-md border border-border px-3 py-1.5 text-sm text-fg-muted hover:bg-surface-sunken hover:text-fg disabled:opacity-50"
		>
			<RefreshCw class={['size-4', loading && 'animate-spin']} aria-hidden="true" />
			<span class="hidden sm:inline">{t('settings.prowlarr.loadIndexers')}</span>
		</button>
	</div>
	<div id={`${id}-hint`} class="grid gap-0.5 text-sm" aria-live="polite">
		{#if error}
			<p class="text-danger">{error}</p>
		{/if}
		{#if problem}
			<p class="text-warn">{problem}</p>
		{:else if unknownStored}
			<p class="text-warn">{t('settings.prowlarr.indexerGone')}</p>
		{/if}
		{#if help}
			<p class="text-fg-muted">{help}</p>
		{/if}
	</div>
</div>
