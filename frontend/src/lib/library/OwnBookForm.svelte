<script lang="ts">
	import { createOwnBook, type OwnBookResult } from '#lib/api/ownBooks.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { bookFromDraft, type Draft } from './ownBook';

	let {
		itemId,
		initial,
		oncreated,
		oncancel
	}: {
		itemId: number;
		/** What the folder or a hit says; the person can correct it. */
		initial: Draft;
		oncreated: (result: OwnBookResult) => void;
		oncancel: () => void;
	} = $props();

	// Taken over once; the person edits it from there.
	// svelte-ignore state_referenced_locally
	let draft = $state<Draft>({ ...initial });
	let busy = $state(false);
	let problem = $state<string | null>(null);

	const book = $derived(bookFromDraft(draft));

	async function create(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		if (!book) return;
		busy = true;
		problem = null;
		try {
			oncreated(await createOwnBook(itemId, book));
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	const input = 'w-full min-w-0 rounded-md border border-border bg-surface px-3 py-1.5 text-sm';
</script>

<form
	onsubmit={create}
	class="grid gap-3 rounded-md border border-border bg-surface px-3 py-3"
	aria-label={t('ownBook.form.title')}
>
	<div class="grid gap-0.5 text-sm">
		<p class="font-medium">{t('ownBook.form.title')}</p>
		<p class="text-fg-muted">{t('ownBook.form.help')}</p>
		{#if draft.source}
			<p class="text-fg-muted">
				{t('ownBook.form.from', { source: t(`ownBook.source.${draft.source}`) })}
			</p>
		{/if}
	</div>
	<div class="grid gap-2 sm:grid-cols-6">
		<label class="grid gap-1 text-sm sm:col-span-3">
			{t('ownBook.field.title')}
			<input bind:value={draft.title} maxlength="500" required class={input} />
		</label>
		<label class="grid gap-1 text-sm sm:col-span-3">
			{t('ownBook.field.authors')}
			<input bind:value={draft.authors} required class={input} />
		</label>
		<label class="grid gap-1 text-sm sm:col-span-3">
			{t('ownBook.field.series')}
			<input bind:value={draft.series} maxlength="255" class={input} />
		</label>
		<label class="grid gap-1 text-sm sm:col-span-1">
			{t('ownBook.field.position')}
			<input bind:value={draft.position} maxlength="32" inputmode="decimal" class={input} />
		</label>
		<label class="grid gap-1 text-sm sm:col-span-2">
			{t('catalog.language')}
			<select bind:value={draft.language} required class={input}>
				<option value="" disabled>{t('ownBook.field.choose')}</option>
				<option value="de">{t('settings.language.de')}</option>
				<option value="en">{t('settings.language.en')}</option>
			</select>
		</label>
	</div>
	<div class="flex flex-wrap items-center gap-2">
		<button
			type="submit"
			disabled={busy || !book}
			class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50"
		>
			{t('ownBook.submit')}
		</button>
		<button
			type="button"
			onclick={oncancel}
			disabled={busy}
			class="rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken disabled:opacity-50"
		>
			{t('ownBook.cancel')}
		</button>
		{#if !book}
			<span class="text-sm text-fg-muted">{t('ownBook.incomplete')}</span>
		{/if}
	</div>
	{#if problem}
		<p class="text-sm text-danger" role="alert">{problem}</p>
	{/if}
</form>
