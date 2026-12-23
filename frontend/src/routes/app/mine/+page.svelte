<script lang="ts">
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { ownEbooks, type Ebook } from '#lib/api/ebooks.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { listWatchlist, type WatchlistItem } from '#lib/api/watchlist.ts';
	import { listWishes, type Wish } from '#lib/api/wishes.ts';
	import { seeMine } from '#lib/app/badge.svelte.ts';
	import { me } from '#lib/app/me.svelte.ts';
	import { myEbooks } from '#lib/ebooks/mine.ts';
	import MyEbookCard from '#lib/ebooks/MyEbookCard.svelte';
	import MyEbookRow from '#lib/ebooks/MyEbookRow.svelte';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { reloadOnLive } from '#lib/live.ts';
	import { answering, enterMine, placeCards, reloadQuestions } from '#lib/mine/answering.svelte.ts';
	import Earlier from '#lib/mine/Earlier.svelte';
	import { mineGroups } from '#lib/mine/groups.ts';
	import QuestionCard from '#lib/mine/QuestionCard.svelte';
	import ReadyCard from '#lib/mine/ReadyCard.svelte';
	import SavedRow from '#lib/mine/SavedRow.svelte';
	import { savedHits } from '#lib/mine/saved.ts';
	import WayRow from '#lib/mine/WayRow.svelte';
	import { watching } from '#lib/watchlist/watching.svelte.ts';
	import { onMount, tick, untrack } from 'svelte';

	// "Meine Hörbücher" (prototype-spec §8, docs/oberflaeche.md#request-app-nutzer): the questions
	// to the person, what is ready to listen, what is on its way, what they saved, and behind a
	// button what is older. Each own request stands in one group (`mineGroups`). E-books, for whom
	// asked for one, have sections of their own next to those (`myEbooks`).

	// Own requests only: the API filters for users of the request app; whoever sees everyone's
	// (admins, approvers) asks for their own by name.
	const login = $derived(page.data.auth?.user?.name ?? null);

	let wishes = $state.raw<Wish[] | null>(null);
	let bookmarks = $state.raw<WatchlistItem[]>([]);
	let ownBooks = $state.raw<Ebook[]>([]);
	/** When the groups were made: "the last 30 days" count from here. */
	let now = $state(Date.now());
	let problem = $state<string | null>(null);
	let earlierOpen = $state(false);
	let earlierList = $state<HTMLElement | null>(null);

	const groups = $derived(
		wishes
			? mineGroups({
					wishes,
					questions: answering.open ?? [],
					bookmarks,
					now,
					locale: i18n.locale,
					approval: me.current?.requires_approval ?? true
				})
			: null
	);
	const cards = $derived(answering.cards ?? groups?.questions ?? []);
	const saved = $derived(groups && wishes ? savedHits(groups.saved, wishes) : []);
	const ebooks = $derived(myEbooks(ownBooks, now));
	const empty = $derived(
		groups !== null && groups.empty && cards.length === 0 && ownBooks.length === 0
	);

	/** Only the newest load counts, should two cross. */
	let loads = 0;

	async function load(): Promise<void> {
		const turn = ++loads;
		try {
			const [found, kept, books] = await Promise.all([
				listWishes([], { requestedBy: login }),
				watching.canWatch ? listWatchlist().catch(() => bookmarks) : Promise.resolve([]),
				ownEbooks().catch(() => ownBooks),
				reloadQuestions()
			]);
			if (turn !== loads) return;
			wishes = found;
			bookmarks = kept;
			ownBooks = books;
			now = Date.now();
			problem = null;
			// The cards keep their order; one answered in this visit stays as its thank-you card.
			if (groups) placeCards(groups.questions);
		} catch (cause) {
			if (turn !== loads) return;
			const found = problemOf(cause);
			problem = t(found.status === null ? 'error.network' : 'portal.book.failed');
		}
	}

	// At first, after every answer and every answer taken back (here, or on a book that lies over
	// the page), and for another login.
	$effect(() => {
		void answering.changes;
		void login;
		untrack(() => void load());
	});

	// Something happened to an own request (asked, answered, found, arrived): show it at once.
	$effect(() =>
		reloadOnLive(() => void load(), {
			kinds: ['wish.', 'release.', 'download.', 'import.', 'ebook.']
		})
	);

	// A book saved or no longer saved (on a book over the page): "Gemerkt" follows.
	const watched = $derived(
		Object.values(watching.items)
			.sort((a, b) => a - b)
			.join(',')
	);
	let watchedBefore: string | null = null;
	$effect(() => {
		const key = watched;
		untrack(() => {
			if (watchedBefore !== null && key !== watchedBefore) void load();
			watchedBefore = key;
		});
	});

	// Once per visit: what arrived until now is seen, and the number on the tab follows. Back
	// from a book's page is the same visit.
	onMount(() => {
		if (enterMine()) void seeMine();
	});

	async function showEarlier(): Promise<void> {
		earlierOpen = true;
		await tick();
		earlierList?.querySelector<HTMLElement>('a')?.focus();
	}

	const sectionHead =
		'mt-7.5 mb-3 flex items-baseline justify-between gap-3 desktop:mt-10 desktop:mb-3.5';
	const ghost =
		'inline-flex min-h-button-sm items-center justify-center rounded-button border border-fg/30 px-4.5 font-semibold text-fg hover:border-fg/60';
</script>

<svelte:head>
	<title>{t('portal.mine.title')} · AudioARR</title>
</svelte:head>

<header>
	<h1 tabindex="-1" class="title-page focus:outline-none">{t('portal.mine.title')}</h1>
	<p class="mt-1 text-fg-muted">{t('portal.mine.lede')}</p>
</header>

<div data-tour="mine" class="pb-4">
	{#if groups === null}
		{#if problem}
			<div class="mt-7.5 grid justify-items-start gap-3">
				<p role="alert">{problem}</p>
				<button type="button" onclick={() => void load()} class={ghost}>
					{t('portal.book.retry')}
				</button>
			</div>
		{:else}
			<p class="mt-7.5 text-fg-muted">{t('common.loading')}</p>
		{/if}
	{:else if empty}
		<div class="mt-7.5 grid justify-items-start gap-3">
			<p class="max-w-prose text-fg-muted">{t('portal.mine.empty')}</p>
			<a href={resolve('/app')} class="font-semibold link">{t('portal.mine.toDiscover')}</a>
		</div>
	{:else}
		{#if cards.length > 0}
			<section aria-labelledby="mine-questions">
				<div class={sectionHead}>
					<h2 id="mine-questions" class="title-section">{t('portal.mine.questions')}</h2>
				</div>
				<div
					class="grid gap-2.5 desktop:grid-cols-[repeat(auto-fill,minmax(20rem,1fr))] desktop:items-start desktop:gap-3"
				>
					{#each cards as question (question.id)}
						<QuestionCard {question} />
					{/each}
				</div>
			</section>
		{/if}

		<!-- From 1200px two columns: what is ready on the left, the rest on the right. -->
		<div
			class={[
				'grid grid-cols-1',
				groups.ready.length + ebooks.ready.length > 0 &&
					'wide:grid-cols-2 wide:items-start wide:gap-x-12'
			]}
		>
			{#if groups.ready.length + ebooks.ready.length > 0}
				<div>
					{#if groups.ready.length > 0}
						<section aria-labelledby="mine-ready">
							<div class={sectionHead}>
								<h2 id="mine-ready" class="title-section">{t('portal.mine.ready')}</h2>
							</div>
							<div class="grid gap-2.5 uw:grid-cols-2">
								{#each groups.ready as { wish } (wish.id)}
									<ReadyCard {wish} {now} />
								{/each}
							</div>
						</section>
					{/if}
					{#if ebooks.ready.length > 0}
						<section aria-labelledby="mine-ebooks-ready">
							<div class={sectionHead}>
								<h2 id="mine-ebooks-ready" class="title-section">{t('ebooks.mine.ready')}</h2>
							</div>
							<div class="grid gap-2.5 uw:grid-cols-2">
								{#each ebooks.ready as ebook (ebook.id)}
									<MyEbookCard {ebook} {now} />
								{/each}
							</div>
						</section>
					{/if}
				</div>
			{/if}

			<div>
				{#if groups.way.length > 0}
					<section aria-labelledby="mine-way">
						<div class={sectionHead}>
							<h2 id="mine-way" class="title-section">{t('portal.mine.way')}</h2>
							<span class="text-sm text-fg-muted tabular-nums" aria-hidden="true">
								{groups.way.length}
							</span>
						</div>
						<ul class="divide-y divide-border">
							{#each groups.way as { wish, line } (wish.id)}
								<li><WayRow {wish} {line} /></li>
							{/each}
						</ul>
					</section>
				{/if}

				{#if ebooks.way.length > 0}
					<section aria-labelledby="mine-ebooks-way">
						<div class={sectionHead}>
							<h2 id="mine-ebooks-way" class="title-section">{t('ebooks.mine.way')}</h2>
							<span class="text-sm text-fg-muted tabular-nums" aria-hidden="true">
								{ebooks.way.length}
							</span>
						</div>
						<ul class="divide-y divide-border">
							{#each ebooks.way as ebook (ebook.id)}
								<li><MyEbookRow {ebook} onchange={() => void load()} /></li>
							{/each}
						</ul>
					</section>
				{/if}

				{#if watching.canWatch}
					<section aria-labelledby="mine-saved">
						<div class={sectionHead}>
							<h2 id="mine-saved" class="title-section">{t('portal.mine.saved')}</h2>
						</div>
						{#if saved.length > 0}
							<SavedRow hits={saved} />
						{:else}
							<p class="text-fg-muted">{t('portal.mine.savedEmpty')}</p>
						{/if}
					</section>
				{/if}
			</div>
		</div>

		{#if groups.earlier.length + ebooks.earlier.length > 0}
			<section aria-labelledby="mine-earlier">
				<div class={sectionHead}>
					<h2 id="mine-earlier" class="title-section text-fg-muted">
						{t('portal.mine.earlier')}
					</h2>
				</div>
				{#if earlierOpen}
					<Earlier items={groups.earlier} bind:list={earlierList} />
					{#if ebooks.earlier.length > 0}
						<h3 class="mt-5 font-semibold text-fg-muted">{t('ebooks.title')}</h3>
						<ul class="divide-y divide-border">
							{#each ebooks.earlier as ebook (ebook.id)}
								<li><MyEbookRow {ebook} onchange={() => void load()} /></li>
							{/each}
						</ul>
					{/if}
				{:else}
					<button type="button" onclick={showEarlier} aria-expanded="false" class={ghost}>
						{t('portal.mine.showEarlier')}
					</button>
				{/if}
			</section>
		{/if}
	{/if}
</div>
