<script lang="ts">
	import { ApiError } from '#lib/api/client.ts';
	import { listAiModels, type SectionChanges } from '#lib/api/settings.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { RefreshCw } from '@lucide/svelte';
	import { untrack } from 'svelte';

	let {
		id,
		label,
		help,
		placeholder,
		value = $bindable(''),
		request,
		ready,
		refresh,
		error
	}: {
		id: string;
		label: string;
		help?: string;
		placeholder?: string;
		value?: string;
		/** Current form values, so models can be listed before the provider is saved. */
		request: () => SectionChanges;
		/** Address or key are there, so asking the provider makes sense. */
		ready: boolean;
		/** Changing this number lists the models again (after a successful test). */
		refresh: number;
		error?: string;
	} = $props();

	let models = $state<string[] | null>(null);
	let problem = $state('');
	let loading = $state(false);

	async function load(): Promise<void> {
		loading = true;
		problem = '';
		try {
			const result = await listAiModels(request());
			models = result.ok ? result.models : null;
			if (!result.ok) {
				problem = result.missing.length ? t('settings.ai.modelsNeedConnection') : result.message;
			}
		} catch (cause) {
			models = null;
			problem =
				cause instanceof ApiError && cause.status !== null
					? t('error.http', { status: cause.status })
					: t('error.network');
		} finally {
			loading = false;
		}
	}

	$effect(() => {
		// Once at the start and after each successful test, not on every keystroke.
		void refresh;
		if (untrack(() => ready)) void load();
	});

	const unknown = $derived(
		models !== null &&
			value.trim() !== '' &&
			!models.includes(value.trim()) &&
			!models.includes(`${value.trim()}:latest`)
	);
</script>

<div class="grid gap-1">
	<label for={id} class="text-sm font-medium">{label}</label>
	<div class="flex gap-2">
		<input
			{id}
			type="text"
			bind:value
			{placeholder}
			list={`${id}-models`}
			spellcheck="false"
			autocomplete="off"
			aria-invalid={error ? 'true' : undefined}
			aria-describedby={`${id}-hint`}
			class={[
				'min-w-0 flex-1 rounded-md border bg-surface px-3 py-1.5 font-mono text-sm',
				error ? 'border-danger' : 'border-border'
			]}
		/>
		<datalist id={`${id}-models`}>
			{#each models ?? [] as model (model)}
				<option value={model}></option>
			{/each}
		</datalist>
		<button
			type="button"
			onclick={load}
			disabled={loading}
			title={t('settings.ai.loadModels')}
			class="flex items-center gap-1 rounded-md border border-border px-3 py-1.5 text-sm text-fg-muted hover:bg-surface-sunken hover:text-fg disabled:opacity-50"
		>
			<RefreshCw class={loading ? 'size-4 animate-spin' : 'size-4'} aria-hidden="true" />
			<span class="hidden sm:inline">{t('settings.ai.loadModels')}</span>
		</button>
	</div>
	<div id={`${id}-hint`} class="grid gap-0.5 text-sm" aria-live="polite">
		{#if error}
			<p class="text-danger">{error}</p>
		{/if}
		{#if problem}
			<p class="text-warn">{problem}</p>
		{:else if unknown}
			<p class="text-warn">{t('settings.ai.modelUnknown')}</p>
		{:else if models !== null}
			<p class="text-fg-muted">{t('settings.ai.modelCount', { count: models.length })}</p>
		{/if}
		{#if help}
			<p class="text-fg-muted">{help}</p>
		{/if}
	</div>
</div>
