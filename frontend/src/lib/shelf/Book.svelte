<script lang="ts">
	import type { CatalogHit } from '#lib/api/catalog.ts';
	import { coverPixels, cssColor } from '#lib/discover/tint.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { BookAudio, BookOpen } from '@lucide/svelte';
	import { spineOf, surname, wordsOf, type Measures, type Media } from './books.ts';
	import { paintOf, type Paint } from './paint.ts';

	/**
	 * A book of the shelf (docs/portal.md): spine and cover are two sides of one body, and the
	 * book turns to show either. Both come from the real cover: the front is the picture itself,
	 * the spine has its colour and a small copy of it. An e-book has an upright cover; until one
	 * is known, or without one, it wears the square cover of the audiobook on a jacket.
	 */
	let {
		book,
		media,
		measures,
		portrait = null,
		facing,
		selected,
		onselect
	}: {
		book: CatalogHit;
		media: Media;
		measures: Measures;
		/** The upright cover of an e-book, once its picture is there. */
		portrait?: string | null;
		/** The cover faces out, not the spine. */
		facing: boolean;
		selected: boolean;
		onselect: () => void;
	} = $props();

	const spine = $derived(spineOf(book, measures));
	const author = $derived(surname(book.authors[0] ?? ''));
	const words = $derived(wordsOf(book.title, author, spine));
	const picture = $derived(measures.front - measures.edge);
	const height = $derived(
		!facing ? spine.height : media === 'ebook' ? measures.height[1] : picture
	);

	/** Read from the cover; `null`: it cannot be read, `undefined`: not known yet. */
	let paint = $state.raw<Paint | null>();
	let failed = $state(false);
	$effect(() => {
		const url = book.cover_url;
		const upright = portrait;
		let current = true;
		failed = false;
		void (async () => {
			// A picture whose pixels may not be read: the other cover has much the same colours.
			const pixels = (upright && (await coverPixels(upright))) || (await coverPixels(url));
			if (current) paint = pixels && paintOf(pixels);
		})();
		return () => {
			current = false;
		};
	});

	const cover = $derived(portrait ?? (failed ? null : book.cover_url));
	/** The square cover on an e-book. */
	const jacket = $derived(media === 'ebook' && portrait === null);
	const ground = $derived(
		paint
			? cssColor(paint.ground)
			: paint === null
				? `var(--spine-${spine.colour})`
				: 'var(--stage)'
	);
	const letters = $derived(paint?.letters === 'dark' ? 'var(--spine-ink)' : 'var(--spine-fg)');
</script>

{#snippet art(size: string)}
	<img
		src={cover}
		alt=""
		loading="lazy"
		referrerpolicy="no-referrer"
		onerror={() => (failed = true)}
		class={['w-full shrink-0 object-cover', size]}
	/>
{/snippet}

<button
	type="button"
	aria-pressed={selected}
	onclick={onselect}
	data-shelf-book={book.asin}
	title={book.title}
	class={['book rounded-cover', { facing }]}
	style:width={`${facing ? measures.front : spine.width}px`}
	style:height={`${height}px`}
	style:color={letters}
	style:--ground={ground}
	style:--spine-width={`${spine.width}px`}
	style:--front-width={`${measures.front}px`}
	style:--edge={`${measures.edge}px`}
>
	<span class="body" aria-hidden="true">
		<span
			class={[
				'spine flex flex-col items-center gap-2 rounded-t-[0.3125rem] pt-2.5',
				{ 'pb-2.5': !cover }
			]}
		>
			<span class="h-1 w-full shrink-0 border-y border-current opacity-35"></span>
			<span
				lang={book.language}
				class={['title min-h-0 flex-1 text-center font-title', { small: words.small }]}
				>{book.title}</span
			>
			{#if words.author}<span class="author shrink-0 font-bold uppercase">{author}</span>{/if}
			{#if cover}{@render art('aspect-square')}{/if}
		</span>
		<span class="cover flex flex-col rounded-l-[0.125rem] rounded-r-[0.3125rem]">
			{#if cover}
				<!-- The catalog's covers are square: on a jacket that says what it is, nothing of the
					 picture is cut off. -->
				{@render art(jacket ? 'aspect-square' : 'h-full')}
				{#if jacket}
					<span
						class="grid min-h-0 flex-1 place-items-center text-[0.6875rem] font-bold tracking-[0.18em] uppercase"
						>{t('shelf.kind.ebook')}</span
					>
				{/if}
			{:else}
				<span class="grid flex-1 content-center justify-items-center gap-2 p-3 text-center">
					{#if media === 'ebook'}<BookOpen class="size-7" />{:else}<BookAudio class="size-7" />{/if}
					<span class="line-clamp-4 font-title text-base leading-tight">{book.title}</span>
					<span class="line-clamp-1 text-xs">{book.authors[0] ?? ''}</span>
				</span>
			{/if}
		</span>
	</span>
	<span class="sr-only">
		{t('shelf.spineLabel', { title: book.title, author: book.authors.join(', ') })}
	</span>
</button>

<style>
	/* The spine and the cover meet at an upright edge; the book turns around it. */
	.book {
		position: relative;
		display: block;
		flex-shrink: 0;
		perspective: 56rem;
		outline-offset: 1px;
		transition:
			width var(--motion-book-turn) var(--motion-ease-answer),
			height var(--motion-book-turn) var(--motion-ease-answer);
	}
	.book[aria-pressed='true'] {
		outline: 2px solid var(--accent);
	}
	.body {
		position: absolute;
		inset: 0 auto 0 0;
		width: 0;
		transform-style: preserve-3d;
		transform: translateX(var(--spine-width)) rotateY(0deg);
		transition: transform var(--motion-book-turn) var(--motion-ease-answer);
	}
	.facing .body {
		transform: translateX(0px) rotateY(-90deg);
	}
	.spine,
	.cover {
		position: absolute;
		inset: 0 auto 0 0;
		overflow: hidden;
		background-color: var(--ground);
		border: 1px solid color-mix(in srgb, currentColor 22%, transparent);
		border-bottom: 0;
		backface-visibility: hidden;
	}
	.spine {
		width: var(--spine-width);
		transform: translateX(-100%);
	}
	/* Down the spine as on a printed book, in as many whole lines as it is thick. */
	.title,
	.author {
		writing-mode: vertical-rl;
	}
	.title {
		max-width: 2lh;
		max-width: round(down, 100%, 1lh);
		overflow: hidden;
		font-size: 0.9375rem;
		line-height: 1.05;
		text-wrap: balance;
		overflow-wrap: anywhere;
		hyphens: auto;
		hyphenate-limit-chars: 10 4 4;
	}
	.small {
		font-size: 0.8125rem;
	}
	.author {
		font-size: 0.625rem;
		letter-spacing: 0.025em;
	}
	/* What still shows of the spine at the left of a cover: the edge of the book. */
	.cover {
		width: var(--front-width);
		border: 0;
		border-left: var(--edge) solid color-mix(in srgb, var(--ground) 72%, black);
		transform-origin: left;
		transform: rotateY(90deg);
	}
	.book:not(.facing) .cover,
	.facing .spine {
		pointer-events: none;
	}
	/* Under a mouse, or reached with the Tab key, a book lets its cover peek out. */
	@media (hover: hover) and (prefers-reduced-motion: no-preference) {
		.book:not(.facing):is(:hover, :focus-visible) .body {
			transform: translateX(var(--spine-width)) rotateY(-20deg);
		}
	}
</style>
