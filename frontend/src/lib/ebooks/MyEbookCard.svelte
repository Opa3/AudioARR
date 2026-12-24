<script lang="ts">
	import type { Ebook } from '#lib/api/ebooks.ts';
	import { coverTint } from '#lib/discover/tint.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { arrivalLine } from '#lib/mine/arrival.ts';
	import EbookCover from './EbookCover.svelte';
	import { readableSince } from './mine.ts';
	import ReadLink from './ReadLink.svelte';

	/**
	 * A finished e-book in "Bereit zum Lesen": a card in the colour of its cover, as the
	 * audiobooks have (`ReadyCard`), with the way into Audiobookshelf.
	 */
	let {
		ebook,
		now
	}: {
		ebook: Ebook;
		/** "heute" and "gestern" count from here, in milliseconds. */
		now: number;
	} = $props();

	let tint = $state<string | null>(null);
	$effect(() => {
		const { portrait_url: upright, cover_url: square } = ebook;
		let current = true;
		void (async () => {
			const found = (await coverTint(upright)) ?? (await coverTint(square));
			if (current) tint = found;
		})();
		return () => {
			current = false;
		};
	});

	const arrived = $derived(
		arrivalLine(readableSince(ebook), now, { locale: i18n.locale, translate: t })
	);
</script>

<article
	class="on-cover grid grid-cols-[5.75rem_minmax(0,1fr)] items-center gap-3.5 rounded-card bg-stage p-4 text-fg desktop:grid-cols-[7.5rem_minmax(0,1fr)] desktop:gap-5 desktop:p-5"
	style:background-color={tint}
>
	<EbookCover portrait={ebook.portrait_url} square={ebook.cover_url} class="w-full" />
	<div class="grid min-w-0 justify-items-start gap-1">
		<h3 class="title-section" lang={ebook.language}>{ebook.title}</h3>
		<p class="text-sm text-on-stage">{ebook.authors.join(', ')}</p>
		{#if arrived}<p class="text-sm text-on-stage">{arrived}</p>{/if}
		{#if ebook.library_url}
			<ReadLink
				href={ebook.library_url}
				title={ebook.title}
				class="mt-2 min-h-button-sm px-4 text-[0.9375rem]"
			/>
		{:else}
			<p class="text-sm text-on-stage">{t('shelf.ebook.done')}</p>
		{/if}
	</div>
</article>
