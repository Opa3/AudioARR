<script lang="ts">
	import type { CatalogHit } from '#lib/api/catalog.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { BookAudio, BookOpen, ChevronLeft, ChevronRight } from '@lucide/svelte';
	import { untrack } from 'svelte';
	import { shelfCount, shelfOf, spineOf, spinesPerShelf, surname, type Media } from './books.ts';

	/**
	 * A bookshelf (docs/portal.md): the first book of the shelf faces out with its cover, the
	 * others stand beside it with their spines. A tap picks a book; more than one shelf is paged.
	 */
	let {
		books,
		media,
		selected,
		onselect,
		label,
		best = false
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
	} = $props();

	let width = $state(0);
	let page = $state(0);
	/** Covers that would not load: their spine colour stands for them. */
	let failed = $state<Record<string, boolean>>({});

	const narrow = $derived(width < 560);
	const cover = $derived(narrow ? 116 : 180);
	const spines = $derived(spinesPerShelf(width || 360, cover));
	const pages = $derived(shelfCount(books.length, spines));
	const shown = $derived(Math.min(page, pages - 1));
	const here = $derived(shelfOf(books, shown, spines));
	const from = $derived(shown * (spines + 1) + 1);

	// Other books (a new search): back to the first shelf.
	$effect(() => {
		void books;
		untrack(() => (page = 0));
	});

	function turn(step: number): void {
		page = shown + step;
		const first = shelfOf(books, page, spines)[0];
		if (first) onselect(first);
	}

	const arrow =
		'grid size-11 place-items-center rounded-full border border-border text-fg-muted hover:text-fg disabled:opacity-35 disabled:hover:text-fg-muted';
</script>

<div bind:clientWidth={width} class="min-w-0">
	<ul
		aria-label={label}
		class="flex h-52 items-end gap-1 overflow-hidden px-1.5 pt-3"
		class:h-72={!narrow}
	>
		{#each here as book, index (book.asin)}
			{@const spine = spineOf(book.asin)}
			{@const on = selected === book.asin}
			<li
				class={[
					'shelf-book flex h-full shrink-0',
					index === 0 ? 'mr-1.5 flex-col items-start justify-end gap-1' : 'items-end'
				]}
				style:animation-delay={`${index * 28}ms`}
			>
				{#if index === 0}
					{#if best && shown === 0}
						<span
							class="rounded-full bg-accent px-2.5 py-0.5 text-[0.6875rem] font-bold text-accent-fg"
							aria-hidden="true">{t('shelf.best')}</span
						>
					{/if}
					<button
						type="button"
						aria-pressed={on}
						onclick={() => onselect(book)}
						data-shelf-book={book.asin}
						class="relative block shrink-0 overflow-hidden rounded-cover outline-offset-2 transition-transform duration-(--motion-hover) hover:-translate-y-1 aria-pressed:outline-2 aria-pressed:outline-accent"
						style:width={`${cover}px`}
						style:height={media === 'ebook' ? `${cover * 1.4}px` : `${cover}px`}
						style:background-color={`var(--spine-${spine.colour})`}
					>
						{#if book.cover_url && !failed[book.asin]}
							<!-- The catalog's covers are square: an e-book wears it on a jacket that says
								 what it is, so nothing of the picture is cut off. -->
							<span class="flex size-full flex-col">
								<img
									src={book.cover_url}
									alt=""
									referrerpolicy="no-referrer"
									onerror={() => (failed[book.asin] = true)}
									class="aspect-square w-full object-cover"
								/>
								{#if media === 'ebook'}
									<span
										class="grid min-h-0 flex-1 place-items-center text-[0.6875rem] font-bold tracking-[0.18em] text-spine-fg uppercase"
										aria-hidden="true">{t('shelf.kind.ebook')}</span
									>
								{/if}
							</span>
						{:else}
							<span class="grid size-full content-center justify-items-center gap-2 p-2">
								{#if media === 'ebook'}
									<BookOpen class="size-7 text-spine-fg" aria-hidden="true" />
								{:else}
									<BookAudio class="size-7 text-spine-fg" aria-hidden="true" />
								{/if}
								<span
									class="line-clamp-4 text-center font-title text-sm text-spine-fg"
									aria-hidden="true">{book.title}</span
								>
							</span>
						{/if}
						<span class="sr-only">
							{t('shelf.spineLabel', { title: book.title, author: book.authors.join(', ') })}
						</span>
					</button>
				{:else}
					<button
						type="button"
						aria-pressed={on}
						onclick={() => onselect(book)}
						data-shelf-book={book.asin}
						title={book.title}
						class="relative flex flex-col items-center justify-between gap-2 overflow-hidden rounded-t-[0.3125rem] border-x border-t border-black/25 py-2.5 text-spine-fg transition-transform duration-(--motion-hover) ease-(--motion-ease-answer) hover:-translate-y-2 aria-pressed:-translate-y-3 aria-pressed:outline-2 aria-pressed:outline-accent"
						style:width={`${spine.width}px`}
						style:height={`${spine.height * 100}%`}
						style:background-color={`var(--spine-${spine.colour})`}
					>
						<span class="h-1 w-full shrink-0 border-y border-spine-fg/35" aria-hidden="true"></span>
						<span
							class="min-h-0 flex-1 truncate font-title text-[0.9375rem] leading-none [writing-mode:vertical-rl]"
							aria-hidden="true">{book.title}</span
						>
						<span
							class="max-h-20 shrink-0 truncate text-[0.625rem] font-bold tracking-wide uppercase [writing-mode:vertical-rl]"
							aria-hidden="true">{surname(book.authors[0] ?? '')}</span
						>
						<span class="sr-only">
							{t('shelf.spineLabel', { title: book.title, author: book.authors.join(', ') })}
						</span>
					</button>
				{/if}
			</li>
		{/each}
	</ul>
	<!-- The board the books stand on: flat wood, its front edge a shade darker. -->
	<div class="h-3 rounded-b-sm border-b-4 border-wood-edge bg-wood" aria-hidden="true"></div>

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
