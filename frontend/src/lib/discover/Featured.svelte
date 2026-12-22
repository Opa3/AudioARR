<script lang="ts">
	import type { DiscoverHit, DiscoverRowItems, DiscoverRowKey } from '#lib/api/discover.ts';
	import { wishOf } from '#lib/book/known.svelte.ts';
	import { durationParts } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { portalState, wishAsks } from '#lib/portal/state.ts';
	import StateWord from '#lib/portal/StateWord.svelte';
	import { untrack } from 'svelte';
	import { bookHref } from './links.ts';
	import { coverTint } from './tint.ts';

	/**
	 * The suggestion at the top of the discover page (docs/entdecken.md): one book, large, on a
	 * ground in the colour of its cover, with up to two more to switch to. It comes from the
	 * first of the personal rows that has something to ask for, so it costs no request of its
	 * own beyond what the rows load anyway. A tap anywhere on it opens the book (the title's
	 * link covers the card); asking for it happens there, and once it is asked for the card says
	 * where it stands. Its colour comes without a fade once the cover is read; a tap on another
	 * pick changes it in `MOTION.heroColour` (nothing moves on load).
	 */
	let {
		rows,
		load
	}: {
		/** The rows the page shows. */
		rows: readonly DiscoverRowKey[];
		/** The items of a row, shared with the rows of the page. */
		load: (key: DiscoverRowKey) => Promise<DiscoverRowItems>;
	} = $props();

	/** Where the suggestion may come from, the most personal first. */
	const SOURCES: readonly DiscoverRowKey[] = [
		'ai_recommendations',
		'because_requested',
		'continue_series',
		'more_by_author',
		'new_releases',
		'popular'
	];
	const PICKS = 3;

	let picks = $state<DiscoverHit[]>([]);
	let about = $state<string | null>(null);
	let chosen = $state(0);
	let tint = $state<string | null>(null);
	/** A tap chose another pick: the colour changes as it comes, not on load. */
	let picked = $state(false);

	function aboutOf(key: DiscoverRowKey, subject: string | null | undefined): string | null {
		if (key === 'ai_recommendations') return null;
		if (subject && key === 'because_requested')
			return t('discover.rowAbout.because_requested', { title: subject });
		if (subject && key === 'more_by_author')
			return t('discover.rowAbout.more_by_author', { name: subject });
		return t(`discover.row.${key}`);
	}

	$effect(() => {
		const sources = SOURCES.filter((key) => rows.includes(key));
		const loader = load;
		let current = true;
		picks = [];
		chosen = 0;
		picked = false;
		void (async () => {
			for (const key of sources) {
				let found: DiscoverRowItems;
				try {
					found = await loader(key);
				} catch {
					continue;
				}
				if (!current) return;
				const open = found.items.filter((hit) => !hit.owned && !hit.wish && hit.cover_url);
				if (open.length > 0) {
					picks = open.slice(0, PICKS);
					about = aboutOf(key, found.subject);
					return;
				}
			}
		})();
		return () => {
			current = false;
		};
	});

	const hit = $derived(picks[chosen] ?? null);

	// The colour of the pick shown. After a tap on another pick the colour before stays until the
	// new one is read, so that it goes from one to the other.
	$effect(() => {
		const url = hit?.cover_url;
		let current = true;
		if (!untrack(() => picked)) tint = null;
		void coverTint(url).then((found) => {
			if (current) tint = found;
		});
		return () => {
			current = false;
		};
	});

	/** Where the book stands once this tab asked for it (the picks are books nobody asked for). */
	const standing = $derived.by(() => {
		const wish = hit ? wishOf(hit) : null;
		if (!hit || !wish) return null;
		return portalState(
			{ status: wish.status, releaseDate: hit.release_date, asksYou: wishAsks(wish) },
			i18n.locale
		);
	});
	const runtime = $derived(
		hit?.runtime_minutes
			? durationParts(hit.runtime_minutes * 60)
					.map((part) => t(part.key, { count: part.count }))
					.join(' ')
			: null
	);
	const facts = $derived(
		hit
			? [
					runtime,
					hit.language ? t(`settings.language.${hit.language}`) : null,
					hit.abridged === false ? t('edition.unabridged') : null
				].filter((fact): fact is string => fact !== null)
			: []
	);
	const byline = $derived.by(() => {
		if (!hit) return '';
		const authors = hit.authors.join(', ');
		const narrator = hit.narrators[0];
		if (authors && narrator) return t('discover.featured.byRead', { authors, narrator });
		if (authors) return t('discover.featured.by', { authors });
		return narrator ? t('discover.narrator', { name: narrator }) : '';
	});
</script>

{#if hit}
	<!--
		The title's link reaches over the whole card: a tap anywhere opens the book. With the
		keyboard on it the card shows the ring; with a mouse over it the cover gets a frame.
	-->
	<section
		aria-label={t('discover.featured.label')}
		data-book-card
		class={[
			'group/featured on-cover relative flex flex-wrap items-center gap-x-9 gap-y-3 rounded-card bg-stage p-3.5 text-scrim-fg has-[h2_a:focus-visible]:outline-2 has-[h2_a:focus-visible]:-outline-offset-4 has-[h2_a:focus-visible]:outline-scrim-fg md:flex-nowrap md:p-8',
			picked &&
				'transition-[background-color] duration-(--motion-hero-colour) ease-(--motion-ease-travel)'
		]}
		style:background-color={tint}
	>
		<div class="flex min-w-0 flex-1 items-center gap-3.5 md:gap-9">
			<div
				class="w-24 shrink-0 overflow-hidden rounded-sm outline-offset-2 outline-scrim-fg md:w-48 md:rounded-md lg:w-58 [@media(hover:hover)]:group-has-[h2_a:hover]/featured:outline-2"
			>
				<img
					src={hit.cover_url}
					alt=""
					referrerpolicy="no-referrer"
					class="aspect-square w-full object-cover"
				/>
			</div>
			<div class="grid min-w-0 flex-1 justify-items-start">
				<p class="text-[0.8125rem] font-semibold text-on-stage md:text-sm">
					{t('discover.featured.label')}{#if about}<span class="hidden md:inline"
							><span aria-hidden="true" class="mx-1.5">·</span>{about}</span
						>{/if}
				</p>
				<h2 class="mt-1 title-book md:mt-2">
					<a
						href={bookHref(hit.asin)}
						class="after:absolute after:inset-0 after:rounded-card hover:underline focus-visible:outline-none"
						>{hit.title}</a
					>
				</h2>
				{#if byline}
					<p
						class="mt-1 hidden text-[1.0625rem] text-on-stage first-letter:uppercase md:mt-2 md:block"
					>
						{byline}
					</p>
					<p class="mt-1 w-full truncate text-sm text-on-stage md:hidden">
						{hit.authors.join(', ') || byline}
					</p>
				{/if}
				{#if hit.reason}
					<p class="mt-2 line-clamp-2 hidden max-w-2xl text-sm text-on-stage md:block">
						{hit.reason}
					</p>
				{/if}
				{#if facts.length > 0}
					<p
						class="mt-1 flex flex-wrap gap-x-3 text-[0.8125rem] font-semibold text-on-stage md:mt-4 md:text-sm"
					>
						{#each facts as fact, index (fact)}
							<span
								class={[
									'first-letter:uppercase',
									index > 0 && 'border-l border-scrim-fg/30 pl-3',
									index > 1 && 'hidden md:inline'
								]}>{fact}</span
							>
						{/each}
					</p>
				{/if}
				{#if standing}
					<div class="mt-5 hidden md:flex">
						<StateWord {standing} large class="min-h-button-sm" />
					</div>
				{/if}
			</div>
		</div>

		{#if picks.length > 1}
			<!-- Above the title's link, so that a pick switches instead of opening the book. -->
			<div
				role="group"
				aria-label={t('discover.featured.more')}
				class="relative z-1 hidden shrink-0 flex-col gap-3 md:flex"
			>
				{#each picks as pick, index (pick.asin)}
					<button
						type="button"
						onclick={() => {
							picked = true;
							chosen = index;
						}}
						aria-pressed={chosen === index}
						title={pick.title}
						class={[
							'rounded-sm',
							chosen === index
								? 'outline-2 outline-offset-2 outline-scrim-fg'
								: 'opacity-50 hover:opacity-80'
						]}
					>
						<img
							src={pick.cover_url}
							alt=""
							referrerpolicy="no-referrer"
							class="size-13 rounded-sm object-cover"
						/>
						<span class="sr-only">{pick.title}</span>
					</button>
				{/each}
			</div>
		{/if}

		{#if standing}
			<div class="flex w-full md:hidden">
				<StateWord {standing} large class="min-h-button-sm" />
			</div>
		{/if}
	</section>
{/if}
