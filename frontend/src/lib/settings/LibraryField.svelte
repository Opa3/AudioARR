<script lang="ts">
	import { ApiError } from '#lib/api/client.ts';
	import {
		listAudiobookshelfLibraries,
		type LibraryChoice,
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
		/** Current form values, so libraries can be listed before the connection is saved. */
		request: () => SectionChanges;
		/** Address and token are there, so asking Audiobookshelf makes sense. */
		ready: boolean;
		/** Changing this number lists the libraries again (after a successful test). */
		refresh: number;
		error?: string;
	} = $props();

	let choices = $state<LibraryChoice[] | null>(null);
	let problem = $state('');
	let loading = $state(false);

	async function load(): Promise<void> {
		loading = true;
		problem = '';
		try {
			const result = await listAudiobookshelfLibraries(request());
			choices = result.ok ? result.libraries : null;
			if (!result.ok) {
				problem = result.missing.length
					? t('settings.audiobookshelf.librariesNeedConnection')
					: result.message;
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

	const selected = $derived(choices?.find((library) => library.id === value));
	const unknownStored = $derived(value !== '' && choices !== null && selected === undefined);
</script>

<div class="grid gap-1">
	<label for={id} class="text-sm font-medium">{label}</label>
	<div class="flex gap-2">
		<select
			{id}
			bind:value
			disabled={choices === null && value === ''}
			aria-invalid={error ? 'true' : undefined}
			aria-describedby={`${id}-hint`}
			class={[
				'min-w-0 flex-1 rounded-md border bg-surface px-3 py-1.5 text-sm disabled:opacity-50',
				error ? 'border-danger' : 'border-border'
			]}
		>
			<option value="">{t('settings.audiobookshelf.noLibrary')}</option>
			{#each choices ?? [] as library (library.id)}
				<option value={library.id}>{library.name}</option>
			{/each}
			{#if value !== '' && selected === undefined}
				<option {value}>{t('settings.audiobookshelf.storedLibrary', { id: value })}</option>
			{/if}
		</select>
		<button
			type="button"
			onclick={load}
			disabled={loading}
			title={t('settings.audiobookshelf.loadLibraries')}
			class="flex items-center gap-1 rounded-md border border-border px-3 py-1.5 text-sm text-fg-muted hover:bg-surface-sunken hover:text-fg disabled:opacity-50"
		>
			<RefreshCw class={['size-4', loading && 'animate-spin']} aria-hidden="true" />
			<span class="hidden sm:inline">{t('settings.audiobookshelf.loadLibraries')}</span>
		</button>
	</div>
	<div id={`${id}-hint`} class="grid gap-0.5 text-sm" aria-live="polite">
		{#if error}
			<p class="text-danger">{error}</p>
		{/if}
		{#if problem}
			<p class="text-warn">{problem}</p>
		{:else if unknownStored}
			<p class="text-warn">{t('settings.audiobookshelf.libraryGone')}</p>
		{:else if selected && selected.folders.length > 0}
			<p class="text-fg-muted">
				{t('settings.audiobookshelf.folders', { folders: selected.folders.join(', ') })}
			</p>
		{/if}
		{#if help}
			<p class="text-fg-muted">{help}</p>
		{/if}
	</div>
</div>
