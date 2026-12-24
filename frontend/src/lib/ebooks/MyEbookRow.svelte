<script lang="ts">
	import type { Ebook } from '#lib/api/ebooks.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { ebookStep, STEPS } from '#lib/shelf/books.ts';
	import { X } from '@lucide/svelte';
	import EbookCover from './EbookCover.svelte';
	import ReadLink from './ReadLink.svelte';
	import { withdrawEbook } from './withdraw.ts';

	/**
	 * An own e-book request on its way, with the four parts of the way as a bar (as `WayRow`), or
	 * one that ended, with its word and the way to read it.
	 */
	let {
		ebook,
		onchange
	}: {
		ebook: Ebook;
		/** The request was taken back. */
		onchange: () => void;
	} = $props();

	const step = $derived(ebook.status === 'done' ? null : ebookStep(ebook.status));
	const word = $derived(
		ebook.progress === null
			? t(`shelf.ebook.${ebook.status}`)
			: `${t(`shelf.ebook.${ebook.status}`)}, ${Math.round(ebook.progress * 100)} %`
	);
</script>

<div class="grid grid-cols-[3.5rem_minmax(0,1fr)_auto] items-center gap-3 py-3">
	<EbookCover portrait={ebook.portrait_url} square={ebook.cover_url} />
	<div class="min-w-0">
		<p class="font-semibold wrap-break-word hyphens-auto" lang={ebook.language}>{ebook.title}</p>
		<p class="truncate text-sm text-fg-muted">{ebook.authors.join(', ')}</p>
		{#if step !== null}
			<span class="mt-2 grid grid-cols-4 gap-1" aria-hidden="true">
				{#each STEPS as name, index (name)}
					<span
						class={[
							'h-1 rounded-[2px]',
							index < step ? 'bg-fg' : index === step ? 'bg-fg/45' : 'bg-border'
						]}
					></span>
				{/each}
			</span>
		{/if}
		<p class={['text-[0.8125rem] text-fg-muted', step === null ? 'mt-0.5' : 'mt-1.5']}>
			{step === null ? word : t('portal.mine.step', { n: step + 1, text: word })}
		</p>
		{#if ebook.library_url}
			<ReadLink
				href={ebook.library_url}
				title={ebook.title}
				class="mt-2 min-h-button-sm px-4 text-[0.9375rem]"
			/>
		{/if}
	</div>
	{#if ebook.actions.includes('cancel')}
		<button
			type="button"
			onclick={() => void withdrawEbook(ebook).then(onchange)}
			aria-label={t('shelf.cancel', { title: ebook.title })}
			class="grid size-11 shrink-0 place-items-center rounded-full text-danger hover:bg-surface-hover"
		>
			<X class="size-5" aria-hidden="true" />
		</button>
	{/if}
</div>
