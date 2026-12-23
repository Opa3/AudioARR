<script lang="ts">
	import type { CatalogHit } from '#lib/api/catalog.ts';
	import { loadPicture, portraits, seekPortraits } from '#lib/ebooks/portraits.svelte.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { ChevronLeft, ChevronRight } from '@lucide/svelte';
	import { untrack } from 'svelte';
	import Book from './Book.svelte';
	import {
		frontsOf,
		GAP,
		groupsOf,
		isNarrow,
		measuresFor,
		perShelf,
		shelfCount,
		shelfOf,
		type Media
	} from './books.ts';

	/**
	 * A bookshelf (docs/portal.md): some books face out with their cover, as many as there is room
	 * for, the others stand between them with their spines. A tap picks a book and turns it to the
	 * front; its neighbour that faced out turns back. More than one shelf is paged.
	 */
	let {
		books,
		media,
		selected,
		onselect,
		label,
		best = false,
		upright = false,
		query = null
	}: {
		books: CatalogHit[];
		media: Media;
		/** ASIN of the picked book. */
		selected: string | null;
		onselect: (book: CatalogHit) => void;
		/** Name of the shelf for screen readers. */
		label: string;
		/** The first book is the best match of a search. */
		best?: boolean;
		/** Look for the upright covers of e-books. */
		upright?: boolean;
		/** The search that found the books. */
		query?: string | null;
	} = $props();

	let width = $state(0);
	let page = $state(0);
	/** The book of each group that was turned to the front last, by the group's first book. */
	let turned = $state<Record<string, string>>({});

	/** The width of the row without its padding. */
	const room = $derived(width - 12);
	const narrow = $derived(isNarrow(room));
	const measures = $derived(measuresFor(room, media));
	const size = $derived(perShelf(room, measures));
	const pages = $derived(shelfCount(books.length, size));
	const shown = $derived(Math.min(page, pages - 1));
	const here = $derived(shelfOf(books, shown, size));
	const from = $derived(shown * size + 1);

	const groups = $derived(groupsOf(here, frontsOf(here.length, room, measures)));
	/** The books that face out, one of every group: the picked one, the last turned or the first. */
	const facing = $derived(
		groups.map((group) => {
			const has = (asin: string | null) => group.some((book) => book.asin === asin);
			const last = turned[group[0].asin] ?? null;
			return has(selected) ? selected : has(last) ? last : group[0].asin;
		})
	);

	// Other books (a new search): back to the first shelf.
	$effect(() => {
		void books;
		untrack(() => {
			page = 0;
			turned = {};
		});
	});

	// Upright covers: only for the books that stand here, a few at a time.
	const asking = $derived(upright && media === 'ebook' && width > 0);
	$effect(() => {
		const language = here.find((book) => book.language !== null)?.language ?? null;
		if (!asking || language === null) return;
		const wanted = { books: here, language, query };
		return untrack(() => seekPortraits(wanted));
	});
	$effect(() => {
		if (!asking) return;
		for (const { asin } of here) {
			const url = portraits.of(asin);
			if (url !== null) untrack(() => loadPicture(url));
		}
	});

	function choose(book: CatalogHit): void {
		const group = groups.find((group) => group.includes(book));
		if (group) turned[group[0].asin] = book.asin;
		onselect(book);
	}

	function turn(step: number): void {
		page = shown + step;
		const first = shelfOf(books, page, size)[0];
		if (first) onselect(first);
	}

	const arrow =
		'grid size-11 place-items-center rounded-full border border-border text-fg-muted hover:text-fg disabled:opacity-35 disabled:hover:text-fg-muted';
</script>

<div bind:clientWidth={width} class="min-w-0">
	<ul
		aria-label={label}
		class={['flex items-end overflow-hidden px-1.5', narrow ? 'h-52' : 'h-72']}
		style:gap={`${GAP}px`}
	>
		<!-- Measured first, so that no book turns only because the shelf found its size. -->
		{#if width > 0}
			{#each here as book, index (book.asin)}
				{@const front = facing.includes(book.asin)}
				<li
					class={['shelf-book focus-within:z-20 hover:z-20', { 'z-10': front }]}
					style:animation-delay={`${index * 28}ms`}
				>
					<Book
						{book}
						{media}
						{measures}
						portrait={asking ? portraits.shown(book.asin) : null}
						facing={front}
						selected={selected === book.asin}
						onselect={() => choose(book)}
					/>
				</li>
			{/each}
		{/if}
	</ul>
	<!-- The board the books stand on: flat wood, its front edge a shade darker, and on it the
		 label for the best match. -->
	<div class="relative h-3 rounded-b-sm border-b-4 border-wood-edge bg-wood" aria-hidden="true">
		{#if best && shown === 0}
			<span
				class="absolute top-0.5 left-3 rounded-sm bg-accent px-2 py-0.5 text-[0.6875rem] font-bold text-accent-fg"
				>{t('shelf.best')}</span
			>
		{/if}
	</div>

	{#if pages > 1}
		<div class="mt-3 flex items-center justify-center gap-3 text-sm text-fg-muted">
			<button
				type="button"
				onclick={() => turn(-1)}
				disabled={shown === 0}
				aria-label={t('shelf.prev')}
				class={arrow}
			>
				<ChevronLeft class="size-5" aria-hidden="true" />
			</button>
			<p class="tabular-nums" aria-live="polite">
				{t('shelf.pager', { page: shown + 1, pages })} ·
				{t('shelf.pagerCount', { from, to: from + here.length - 1, total: books.length })}
			</p>
			<button
				type="button"
				onclick={() => turn(1)}
				disabled={shown >= pages - 1}
				aria-label={t('shelf.next')}
				class={arrow}
			>
				<ChevronRight class="size-5" aria-hidden="true" />
			</button>
		</div>
	{/if}
</div>
