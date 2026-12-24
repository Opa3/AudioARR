<script lang="ts">
	import { page } from '$app/state';
	import { can } from '#lib/api/auth.ts';
	import type { CatalogHit } from '#lib/api/catalog.ts';
	import { createEbook, type Ebook } from '#lib/api/ebooks.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { refreshMe } from '#lib/app/me.svelte.ts';
	import { wishOf } from '#lib/book/known.svelte.ts';
	import { requestBook, requesting } from '#lib/book/requesting.svelte.ts';
	import { isLocked } from '#lib/book/unlocking.svelte.ts';
	import LanguageBadge from '#lib/components/LanguageBadge.svelte';
	import { editionFacts } from '#lib/discover/facts.ts';
	import { bookHref } from '#lib/discover/links.ts';
	import EbookCover from '#lib/ebooks/EbookCover.svelte';
	import { portraits } from '#lib/ebooks/portraits.svelte.ts';
	import ReadLink from '#lib/ebooks/ReadLink.svelte';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { portalState, stateWord, wishAsks } from '#lib/portal/state.ts';
	import { toast } from '#lib/portal/toast.svelte.ts';
	import { Check, LoaderCircle, ShoppingBasket } from '@lucide/svelte';
	import { ebookOf, type Media } from './books.ts';
	import { cart } from './cart.svelte.ts';
	import { flyToCart } from './fly.ts';

	/** The picked book of the shelf on its paper card: what it is, and how to get it. */
	let {
		book,
		media,
		best = false,
		cover = false,
		ebooks,
		onebook
	}: {
		book: CatalogHit;
		media: Media;
		/** It is the best match of the search. */
		best?: boolean;
		/** With its cover: in the list, where no shelf above shows it. */
		cover?: boolean;
		/** The own e-book requests. */
		ebooks: readonly Ebook[];
		/** An e-book was requested here. */
		onebook: (ebook: Ebook) => void;
	} = $props();

	const mayRequest = $derived(can(page.data.auth?.user, 'request'));
	const portrait = $derived(media === 'ebook' ? portraits.of(book.asin) : null);
	const item = $derived({
		media,
		asin: book.asin,
		title: book.title,
		authors: book.authors,
		cover_url: book.cover_url,
		portrait_url: portrait
	});
	const inCart = $derived(cart.has(item));

	const wish = $derived(wishOf(book));
	const audioStanding = $derived(
		portalState(
			{
				owned: book.owned,
				status: wish?.status ?? null,
				releaseDate: book.release_date,
				locked: isLocked(book),
				asksYou: wishAsks(wish)
			},
			i18n.locale
		)
	);
	const ebook = $derived(media === 'ebook' ? ebookOf(book, ebooks) : null);
	/** Where it stands already, in words; `null`: it can be requested. */
	const standing = $derived(
		media === 'ebook'
			? ebook
				? t(`shelf.ebook.${ebook.status}`)
				: null
			: audioStanding
				? stateWord(audioStanding, t)
				: null
	);

	const series = $derived(book.series[0] ?? null);
	const facts = $derived(media === 'audio' ? editionFacts(book) : []);
	const year = $derived(media === 'ebook' ? (book.release_date?.slice(0, 4) ?? null) : null);

	let card = $state<HTMLElement | null>(null);
	let sending = $state(false);
	const busy = $derived(media === 'audio' ? requesting.has(book.asin) : sending);

	function toCart(event: MouseEvent): void {
		if (!cart.add(item)) return;
		const from =
			document.querySelector(`[data-shelf-book="${CSS.escape(book.asin)}"]`) ??
			(event.currentTarget as Element);
		flyToCart(from, document.querySelector('[data-cart-button]'));
	}

	async function request(): Promise<void> {
		if (media === 'audio') {
			await requestBook({
				asin: book.asin,
				title: book.title,
				wish: { edition_asin: book.asin, undoable: true }
			});
			return;
		}
		sending = true;
		try {
			const made = await createEbook({ asin: book.asin });
			onebook(made);
			// Someone else had asked for it before, and it is there already.
			const there = made.status === 'done';
			toast.show({ title: t(there ? 'shelf.ebook.done' : 'shelf.requested'), text: book.title });
			void refreshMe();
		} catch (cause) {
			toast.show({ title: problemOf(cause).message ?? t('error.network'), text: book.title });
		} finally {
			sending = false;
		}
	}

	const button =
		'inline-flex min-h-button-sm items-center justify-center gap-2 rounded-button px-5 font-bold transition-transform duration-(--motion-press) active:scale-97';
</script>

<article
	bind:this={card}
	class="on-cream grid gap-3 rounded-card border border-cream-border bg-cream p-5 text-cream-fg"
	aria-labelledby="shelf-selected-title"
>
	<p class="text-[0.6875rem] font-bold tracking-[0.14em] text-cream-muted uppercase">
		{t(best ? 'shelf.selectedBest' : 'shelf.selected')}
	</p>
	<div class="flex items-start gap-4">
		{#if cover && media === 'ebook'}
			<EbookCover
				{portrait}
				square={book.cover_url}
				shelfBook={book.asin}
				class="w-20 desktop:w-28"
			/>
		{:else if cover && book.cover_url}
			<img
				src={book.cover_url}
				alt=""
				referrerpolicy="no-referrer"
				data-shelf-book={book.asin}
				class="size-20 shrink-0 rounded-cover object-cover desktop:size-28"
			/>
		{/if}
		<div class="grid min-w-0 gap-1">
			<h3 id="shelf-selected-title" class="font-title text-2xl leading-tight italic">
				{book.title}
			</h3>
			<p class="text-sm">
				{book.authors.join(', ')}{#if year}&nbsp;· {year}{/if}
			</p>
			{#if media === 'audio' && book.narrators.length > 0}
				<p class="text-sm text-cream-muted">
					{t('shelf.byNarrator', { names: book.narrators.join(', ') })}
				</p>
			{/if}
			<p class="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-cream-muted">
				<LanguageBadge language={book.language} />
				{#if series}
					<span>
						{series.position
							? t('shelf.series', { name: series.name, position: series.position })
							: series.name}
					</span>
				{/if}
				{#each facts as fact (fact)}<span>{fact}</span>{/each}
			</p>
		</div>
	</div>

	<div class="flex flex-wrap items-center gap-2.5">
		{#if standing}
			<p class="inline-flex min-h-button-sm items-center gap-2 font-bold">
				<Check class="size-5 text-ok" aria-hidden="true" />
				{standing}
			</p>
			{#if ebook?.library_url}
				<ReadLink href={ebook.library_url} title={book.title} class="min-h-button-sm px-5" />
			{/if}
		{:else if mayRequest}
			<button
				type="button"
				onclick={request}
				disabled={busy}
				class={[button, 'bg-accent text-accent-fg disabled:opacity-60']}
			>
				{#if busy}
					<LoaderCircle class="size-4.5 animate-spin" aria-hidden="true" />
					{t('shelf.requesting')}
				{:else}
					{t(media === 'ebook' ? 'shelf.requestEbook' : 'shelf.request')}
				{/if}
			</button>
			<button
				type="button"
				onclick={toCart}
				aria-disabled={inCart}
				class={[button, 'border-2 border-cream-fg/70']}
			>
				{#if inCart}
					<Check class="size-4.5" aria-hidden="true" />
					{t('shelf.cart.added')}
				{:else}
					<ShoppingBasket class="size-4.5" aria-hidden="true" />
					{t('shelf.cart.add')}
				{/if}
			</button>
		{/if}
		<!-- Not at the far right: the cart button floats there. -->
		<a
			href={bookHref(book.asin)}
			class="py-1 text-sm font-bold underline underline-offset-4 desktop:ml-2"
		>
			{t('shelf.more')}
		</a>
	</div>
</article>
