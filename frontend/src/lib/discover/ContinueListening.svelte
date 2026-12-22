<script lang="ts">
	import type { DiscoverHit } from '#lib/api/discover.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { sameWish, wishOf } from '#lib/book/known.svelte.ts';
	import { isLocked, libraryUrlOf } from '#lib/book/unlocking.svelte.ts';
	import { formatDate, isUndated } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { scrollBehavior } from '#lib/motion.ts';
	import { portalState, wishAsks } from '#lib/portal/state.ts';
	import StateWord from '#lib/portal/StateWord.svelte';
	import { BookAudio, ChevronLeft, ChevronRight, ExternalLink, Play } from '@lucide/svelte';
	import { isUpcoming } from './facts.ts';
	import { bookHref } from './links.ts';
	import { heardPercent, timeLeft, volumeOf } from './listening.ts';
	import { coverTint } from './tint.ts';

	/**
	 * The row "Weiterhören" (docs/entdecken.md): the books someone is in, in Audiobookshelf, as
	 * wide cards on a ground in the colour of their cover. The line under the book is its
	 * progress; below it stands the next volume of the series, which opens its book (asked for
	 * there) or, once it is in the library, Audiobookshelf. A next volume the own account in
	 * Audiobookshelf does not show yet has no link there, only its word: its book unlocks it.
	 * Loads itself.
	 */
	let {
		title,
		load
	}: {
		title: string;
		/** Called again whenever it changes (e.g. with another language). */
		load: () => Promise<DiscoverHit[]>;
	} = $props();

	let items = $state<DiscoverHit[] | null>(null);
	let problem = $state<string | null>(null);
	let tints = $state<Record<string, string>>({});
	let broken = $state<Record<string, boolean>>({});
	let scroller = $state<HTMLDivElement | null>(null);

	$effect(() => {
		const loader = load;
		let current = true;
		items = null;
		problem = null;
		loader().then(
			(found) => {
				if (!current) return;
				items = found.filter((hit) => hit.listening);
				for (const hit of found) {
					void coverTint(hit.cover_url).then((tint) => {
						if (current && tint) tints[hit.asin] = tint;
					});
				}
			},
			(cause: unknown) => {
				if (current) problem = problemOf(cause).message ?? t('error.network');
			}
		);
		return () => {
			current = false;
		};
	});

	/**
	 * "Danach · Band 3"; for an announced volume its day instead of "Danach": the line is short.
	 * `dated`: the word of its request says the release day already ("Erscheint am …").
	 */
	function nextLabel(next: DiscoverHit, volume: string | null, dated: boolean): string {
		const number = volume ? t('discover.listening.volume', { position: volume }) : null;
		const parts =
			isUpcoming(next) && next.release_date && !dated
				? [
						number,
						isUndated(next.release_date)
							? t('discover.releaseOpen')
							: t('discover.releaseOn', { date: formatDate(next.release_date, i18n.locale) })
					]
				: [t('discover.listening.next'), number];
		return parts.filter((part) => part !== null).join(' · ');
	}

	function scroll(direction: number): void {
		scroller?.scrollBy({
			left: direction * scroller.clientWidth * 0.8,
			behavior: scrollBehavior()
		});
	}

	const action =
		'inline-flex h-7.5 shrink-0 items-center justify-center gap-1.5 rounded-[5px] bg-accent px-2.5 text-[0.8125rem] font-bold text-accent-fg';
</script>

{#if items === null || items.length > 0 || problem}
	<section class="grid grid-cols-1 gap-3.5" aria-label={title}>
		<header class="flex items-center justify-between gap-3">
			<h2 class="title-section">{title}</h2>
			{#if items && items.length > 2}
				<div class="flex items-center gap-1.5">
					<button
						type="button"
						onclick={() => scroll(-1)}
						class="hidden size-7.5 place-items-center rounded-md border border-border text-fg-muted hover:border-border-strong hover:text-fg md:grid"
						aria-label={t('discover.scrollBack')}
					>
						<ChevronLeft class="size-4" aria-hidden="true" />
					</button>
					<button
						type="button"
						onclick={() => scroll(1)}
						class="hidden size-7.5 place-items-center rounded-md border border-border text-fg-muted hover:border-border-strong hover:text-fg md:grid"
						aria-label={t('discover.scrollOn')}
					>
						<ChevronRight class="size-4" aria-hidden="true" />
					</button>
				</div>
			{/if}
		</header>
		{#if problem}
			<p class="text-sm text-danger" role="alert">{problem}</p>
		{:else if items === null}
			<div class="flex gap-4 overflow-hidden" aria-busy="true">
				{#each [0, 1, 2] as index (index)}
					<div class="h-42 w-72 shrink-0 rounded-lg bg-surface-sunken md:h-52 md:w-100"></div>
				{/each}
				<span class="sr-only">{t('common.loading')}</span>
			</div>
		{:else}
			<div
				bind:this={scroller}
				class="-mx-1 flex snap-x scroll-px-1 gap-2.5 overflow-x-auto px-1 pb-2 md:gap-4"
			>
				{#each items as hit (hit.asin)}
					{@const heard = hit.listening}
					{@const next = hit.next_volume ?? null}
					{#if heard}
						{@const left = timeLeft(heard)}
						<article
							class="on-cover flex w-72 shrink-0 snap-start flex-col overflow-hidden rounded-lg bg-stage text-scrim-fg md:w-100"
							style:background-color={tints[hit.asin]}
						>
							<div class="flex min-h-28 flex-1 gap-3 p-3 md:min-h-37 md:gap-3.5 md:p-4">
								<div class="flex min-w-0 flex-1 flex-col items-start">
									{#if hit.authors.length > 0}
										<span class="w-full truncate text-[0.8125rem] font-medium text-scrim-fg/80">
											{hit.authors.join(', ')}
										</span>
									{/if}
									<a
										href={bookHref(hit.asin)}
										class="mt-px line-clamp-2 text-base leading-tight font-bold tracking-[-0.015em] hover:underline md:text-[1.09375rem]"
									>
										{hit.title}
									</a>
									<span class="mt-auto max-w-full pt-1.5">
										{#if heard.finished}
											<StateWord word={t('discover.listening.finished')} dot="ok" />
										{:else}
											<span class="block truncate text-[0.8125rem] font-semibold text-scrim-fg/80">
												<span class="text-scrim-fg">{heardPercent(heard)}</span>{#if left}<span
														aria-hidden="true"
														class="mx-1.5">·</span
													>{left}{/if}
											</span>
										{/if}
									</span>
								</div>
								{@render cover(hit, !heard.finished)}
							</div>

							<!-- The line between the book and what follows it is how far the book is heard. -->
							<div
								role="progressbar"
								aria-valuemin="0"
								aria-valuemax="100"
								aria-valuenow={Math.round(heard.progress * 100)}
								aria-valuetext={t('discover.listening.heard', { percent: heardPercent(heard) })}
								class="h-[3px] shrink-0 bg-scrim-ink/30"
							>
								<span
									class="block h-full bg-scrim-fg"
									style:width={`${Math.round(Math.min(1, Math.max(0, heard.progress)) * 100)}%`}
								></span>
							</div>

							{#if next}
								{@const volume = volumeOf(hit, next)}
								{@const wish = wishOf(next)}
								{@const nextUrl = next.owned ? libraryUrlOf(next) : null}
								{@const shown = portalState(
									{
										owned: next.owned,
										status: wish?.status ?? null,
										progress: sameWish(wish, next.wish) ? next.progress : null,
										releaseDate: next.release_date,
										locked: isLocked(next),
										asksYou: wishAsks(wish)
									},
									i18n.locale
								)}
								<div class="flex items-center gap-2.5 bg-scrim-ink/20 px-3 py-2.5 md:px-4">
									{#if next.cover_url && !broken[next.asin]}
										<img
											src={next.cover_url}
											alt=""
											loading="lazy"
											referrerpolicy="no-referrer"
											onerror={() => (broken[next.asin] = true)}
											class="hidden size-9 shrink-0 rounded-sm object-cover md:block"
										/>
									{/if}
									<a href={bookHref(next.asin)} class="group/next grid min-w-0 flex-1">
										<span class="truncate text-xs font-semibold text-scrim-fg/75">
											{nextLabel(next, volume, shown?.state === 'release')}
										</span>
										<span class="truncate text-sm font-semibold group-hover/next:underline">
											{next.title}
										</span>
									</a>
									{#if nextUrl}
										<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -- Audiobookshelf -->
										<a
											href={nextUrl}
											target="_blank"
											rel="external noopener noreferrer"
											title={t('discover.listening.openNext', { title: next.title })}
											class={action}
										>
											{t('portal.listen')}
											<ExternalLink class="size-3.5" aria-hidden="true" />
										</a>
									{:else if shown}
										<StateWord standing={shown} class="max-w-[45%] shrink-0" />
									{/if}
								</div>
							{:else if !heard.finished && hit.library_url}
								<!-- Nothing follows: the strip is the way back into the book, as high as the others. -->
								<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -- Audiobookshelf -->
								<a
									href={hit.library_url}
									target="_blank"
									rel="external noopener noreferrer"
									class="flex min-h-14 items-center justify-between gap-2.5 bg-scrim-ink/20 px-3 py-2.5 text-sm font-semibold text-scrim-fg/80 hover:text-scrim-fg md:px-4"
								>
									<span class="truncate">{t('discover.listening.resumeIn')}</span>
									<ExternalLink class="size-4 shrink-0" aria-hidden="true" />
								</a>
							{/if}
						</article>
					{/if}
				{/each}
			</div>
		{/if}
	</section>
{/if}

{#snippet cover(hit: DiscoverHit, playable: boolean)}
	{@const picture = hit.cover_url && !broken[hit.asin] ? hit.cover_url : null}
	{#if playable && hit.library_url}
		<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -- Audiobookshelf -->
		<a
			href={hit.library_url}
			target="_blank"
			rel="external noopener noreferrer"
			title={t('discover.listening.resume', { title: hit.title })}
			class="relative size-22 shrink-0 self-center overflow-hidden rounded-sm md:size-28"
		>
			{@render image(hit, picture)}
			<span
				class="absolute right-1.5 bottom-1.5 grid size-8 place-items-center rounded-full bg-stage inset-ring inset-ring-scrim-fg/25"
			>
				<Play class="size-3.5 translate-x-px fill-current" aria-hidden="true" />
			</span>
			<span class="sr-only">{t('discover.listening.resume', { title: hit.title })}</span>
		</a>
	{:else}
		<a
			href={bookHref(hit.asin)}
			tabindex="-1"
			aria-hidden="true"
			class="size-22 shrink-0 self-center overflow-hidden rounded-sm md:size-28"
		>
			{@render image(hit, picture)}
		</a>
	{/if}
{/snippet}

{#snippet image(hit: DiscoverHit, picture: string | null)}
	{#if picture}
		<img
			src={picture}
			alt=""
			loading="lazy"
			referrerpolicy="no-referrer"
			onerror={() => (broken[hit.asin] = true)}
			class="size-full object-cover"
		/>
	{:else}
		<span class="grid size-full place-items-center bg-scrim-ink/30 text-scrim-fg/60">
			<BookAudio class="size-1/3" aria-hidden="true" />
		</span>
	{/if}
{/snippet}
