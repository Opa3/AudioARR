<script lang="ts">
	import type { Language } from '#lib/api/catalog.ts';
	import { createEbook, type Ebook } from '#lib/api/ebooks.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { refreshMe } from '#lib/app/me.svelte.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { ChevronDown } from '@lucide/svelte';
	import { untrack } from 'svelte';

	/** An e-book the catalog does not know: title and author, typed in. */
	let {
		query,
		language,
		onebook
	}: {
		/** What was searched for: stands in the title to start with. */
		query: string;
		language: Language;
		onebook: (ebook: Ebook) => void;
	} = $props();

	let title = $state('');
	let author = $state('');
	let chosen = $state<Language>('de');
	let sending = $state(false);
	let problem = $state<string | null>(null);
	let sent = $state<string | null>(null);

	$effect(() => {
		const words = query;
		const wanted = language;
		untrack(() => {
			title = words;
			chosen = wanted;
			problem = null;
			sent = null;
		});
	});

	async function submit(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		sending = true;
		problem = null;
		sent = null;
		try {
			const ebook = await createEbook({ title, author, language: chosen });
			sent = ebook.title;
			author = '';
			onebook(ebook);
			void refreshMe();
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			sending = false;
		}
	}

	const field =
		'min-h-button-sm w-full min-w-0 rounded-panel border border-border bg-surface px-3 text-fg';
</script>

<details class="group rounded-card border border-border bg-surface-raised">
	<summary
		class="flex min-h-button cursor-pointer list-none items-center justify-between gap-3 px-4 font-bold [&::-webkit-details-marker]:hidden"
	>
		{t('shelf.byHand.title')}
		<ChevronDown class="size-5 transition-transform group-open:rotate-180" aria-hidden="true" />
	</summary>
	<form onsubmit={submit} class="grid gap-3 px-4 pb-4 sm:grid-cols-2">
		<label class="grid gap-1 text-sm text-fg-muted">
			{t('shelf.byHand.titleField')}
			<input bind:value={title} required maxlength="300" class={field} />
		</label>
		<label class="grid gap-1 text-sm text-fg-muted">
			{t('shelf.byHand.author')}
			<input bind:value={author} required maxlength="300" class={field} />
		</label>
		<label class="grid gap-1 text-sm text-fg-muted">
			{t('shelf.byHand.language')}
			<select bind:value={chosen} class={field}>
				<option value="de">{t('settings.language.de')}</option>
				<option value="en">{t('settings.language.en')}</option>
			</select>
		</label>
		<button
			type="submit"
			disabled={sending}
			class="min-h-button-sm self-end rounded-button bg-accent px-5 font-bold text-accent-fg disabled:opacity-60"
		>
			{sending ? t('shelf.requesting') : t('shelf.requestEbook')}
		</button>
		<p class="text-sm sm:col-span-2" role="status">
			{#if problem}<span class="text-warn">{problem}</span>{/if}
			{#if sent}<span class="text-ok">{t('shelf.byHand.sent', { title: sent })}</span>{/if}
		</p>
	</form>
</details>
