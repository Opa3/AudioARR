<script lang="ts">
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import {
		chapterViewCount,
		checkChapters,
		listChapters,
		repairSureChapters,
		type ChapterItem,
		type ChapterPage,
		type ChapterStatus,
		type ChapterView
	} from '#lib/api/chapters.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import ChapterRow from '#lib/chapters/ChapterRow.svelte';
	import { chapterViewFrom, chapterViewLabel, chapterViewNames } from '#lib/chapters/labels.ts';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { ArrowLeft, RefreshCw, Search } from '@lucide/svelte';
	import { untrack } from 'svelte';

	const PAGE = 50;
	/** The API hands out at most this many books at once. */
	const MOST = 500;

	/** The view lives in the address, so that other pages can link to one. */
	const view = $derived(chapterViewFrom(page.url.searchParams.get('view')) ?? 'problems');

	/** Typed into the search, and what the list was last asked for. */
	// "?q=…" from the overview of the full check.
	let find = $state(page.url.searchParams.get('q') ?? '');
	let finding = $state(page.url.searchParams.get('q')?.trim() ?? '');
	/** Numbers and state of the check, without the books. */
	let overview = $state<Omit<ChapterPage, 'items' | 'total'> | null>(null);
	let items = $state<ChapterItem[] | null>(null);
	let total = $state(0);
	let problem = $state<string | null>(null);
	let loadingMore = $state(false);
	let busy = $state(false);
	let notice = $state<string | null>(null);
	let actionProblem = $state<string | null>(null);

	const summary = $derived(overview?.summary ?? null);
	const working = $derived((overview?.running ?? false) || (overview?.repairing ?? false));
	/** Files as chapters are replaced on their own, apart from what is missing or broken. */
	const sureStatuses = $derived<ChapterStatus[]>(
		view === 'tracks' ? ['tracks'] : ['missing', 'broken']
	);
	const sureCount = $derived(
		summary === null ? 0 : view === 'tracks' ? summary.sure_tracks : summary.sure
	);
	const offersAll = $derived(
		sureCount > 0 &&
			(view === 'problems' || view === 'missing' || view === 'broken' || view === 'tracks')
	);

	function take(loaded: ChapterPage): void {
		overview = {
			summary: loaded.summary,
			running: loaded.running,
			repairing: loaded.repairing,
			last_run: loaded.last_run,
			auto_repair: loaded.auto_repair
		};
	}

	/** The list as far as it is shown, and the numbers. */
	async function load(): Promise<void> {
		try {
			const loaded = await listChapters({
				view,
				q: finding || undefined,
				limit: Math.min(MOST, Math.max(PAGE, items?.length ?? 0))
			});
			take(loaded);
			items = loaded.items;
			total = loaded.total;
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	async function loadMore(): Promise<void> {
		if (!items) return;
		loadingMore = true;
		try {
			const loaded = await listChapters({
				view,
				q: finding || undefined,
				limit: PAGE,
				offset: items.length
			});
			const known = new Set(items.map((item) => item.library_item_id));
			items.push(...loaded.items.filter((item) => !known.has(item.library_item_id)));
			total = loaded.total;
			take(loaded);
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			loadingMore = false;
		}
	}

	/** A book changed in its row: it stays where it is, only the numbers are asked again. */
	async function changed(next: ChapterItem): Promise<void> {
		const index = items?.findIndex((item) => item.library_item_id === next.library_item_id) ?? -1;
		if (items && index >= 0) items[index] = next;
		try {
			take(await listChapters({ view, q: finding || undefined, limit: 1 }));
		} catch {
			// The numbers follow with the next reload.
		}
	}

	// Typing asks once the keys rest.
	$effect(() => {
		const typed = find.trim();
		const timer = setTimeout(() => (finding = typed), 250);
		return () => clearTimeout(timer);
	});

	// Another view or text starts at the top again.
	$effect(() => {
		void view;
		void finding;
		untrack(() => {
			items = null;
			notice = null;
			void load();
		});
	});

	// While AudioARR checks or repairs, keep the page current.
	$effect(() => {
		if (!working) return;
		const timer = setInterval(load, 5_000);
		return () => clearInterval(timer);
	});

	async function pickView(next: ChapterView): Promise<void> {
		if (next === view) return;
		await goto(
			resolve(next === 'problems' ? '/library/chapters' : `/library/chapters?view=${next}`),
			{ reset: false, replace: true }
		);
	}

	async function start(run: () => Promise<string | null>): Promise<void> {
		busy = true;
		actionProblem = null;
		notice = null;
		try {
			notice = await run();
			await load();
		} catch (cause) {
			actionProblem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	const checkNow = (): Promise<void> =>
		start(async () => {
			await checkChapters();
			return null;
		});

	const repairAll = (): Promise<void> =>
		start(async () => {
			const { queued } = await repairSureChapters(sureStatuses);
			return t('chapterMarks.queued', { count: queued });
		});

	const emptyText = $derived(
		finding
			? t('chapterMarks.empty.filtered')
			: summary?.checked === 0
				? t('chapterMarks.empty.never')
				: view === 'problems'
					? t('chapterMarks.empty.problems')
					: t('chapterMarks.empty.view')
	);
	const lastRun = $derived(overview?.last_run ?? null);
</script>

<p class="mb-2">
	<a
		href={resolve('/library')}
		class="inline-flex items-center gap-1 text-sm text-fg-muted hover:text-fg"
	>
		<ArrowLeft class="size-4" aria-hidden="true" />
		{t('library.title')}
	</a>
</p>

<PageHeader
	title={t('chapterMarks.title')}
	note={summary === null
		? undefined
		: summary.checked_at
			? t('chapterMarks.checkedAt', {
					when: formatRelative(summary.checked_at, i18n.locale),
					count: summary.checked
				})
			: t('chapterMarks.neverChecked')}
>
	{#snippet actions()}
		<button
			type="button"
			onclick={checkNow}
			disabled={busy || (overview?.running ?? false)}
			class="inline-flex h-9.5 items-center gap-2 rounded-md border border-border-strong px-4 text-sm font-bold hover:bg-surface-hover disabled:opacity-50"
		>
			<RefreshCw class="size-4" aria-hidden="true" />
			{t('chapterMarks.checkNow')}
		</button>
	{/snippet}
</PageHeader>

<div class="flex max-w-5xl flex-col gap-4 uw:max-w-none">
	<div class="grid gap-1.5">
		<p class="max-w-3xl text-fg-muted">{t('chapterMarks.help')}</p>
		{#if overview}
			<p class="text-sm text-fg-muted">
				{t(overview.auto_repair ? 'chapterMarks.auto.on' : 'chapterMarks.auto.off')}
				<a href={resolve('/settings/library')} class="link">{t('chapterMarks.auto.settings')}</a>
			</p>
		{/if}
	</div>

	{#if overview?.running}
		<p class="text-sm text-info" role="status">{t('chapterMarks.running')}</p>
	{:else if lastRun?.result?.status === 'not_configured'}
		<p class="text-sm text-warn" role="status">{t('chapterMarks.notConfigured')}</p>
	{:else if lastRun?.status === 'failed'}
		<p class="text-sm break-words text-danger" role="alert">
			{t('chapterMarks.failed', { error: lastRun.error ?? '' })}
		</p>
	{:else if summary && summary.waiting > 0}
		<p class="text-sm text-fg-muted">{t('chapterMarks.waiting', { count: summary.waiting })}</p>
	{/if}
	{#if overview?.repairing}
		<p class="text-sm text-info" role="status">{t('chapterMarks.repairing')}</p>
	{/if}
	{#if actionProblem}
		<p class="text-sm break-words text-danger" role="alert">{actionProblem}</p>
	{/if}

	<section class="min-w-0" aria-label={t('chapterMarks.title')}>
		<!-- The views with their numbers; at the side a text narrows the list. -->
		<div class="flex flex-wrap items-center gap-x-6 border-b border-border">
			<div
				class="-mb-px flex min-w-0 flex-[1_1_28rem] gap-x-6 overflow-x-auto"
				role="group"
				aria-label={t('chapterMarks.views')}
			>
				{#each chapterViewNames as name (name)}
					<button
						type="button"
						onclick={() => pickView(name)}
						aria-pressed={view === name}
						class={[
							'inline-flex h-10.5 shrink-0 items-center gap-1.5 border-b-2 text-sm font-semibold whitespace-nowrap',
							view === name ? 'border-fg text-fg' : 'border-transparent text-fg-muted hover:text-fg'
						]}
					>
						{t(chapterViewLabel[name])}
						{#if summary}
							<span class="text-[0.78125rem] font-medium text-fg-faint tabular-nums">
								{chapterViewCount(name, summary)}
							</span>
						{/if}
					</button>
				{/each}
			</div>
			<div class="flex flex-[0_1_auto] items-center py-1">
				<div
					class="flex h-8.5 w-56 items-center gap-2 rounded-md border border-border bg-surface-raised px-2.5 text-fg-faint focus-within:border-border-strong"
				>
					<Search class="size-[0.9375rem] shrink-0" aria-hidden="true" />
					<label class="sr-only" for="chapters-find">{t('chapterMarks.search')}</label>
					<input
						id="chapters-find"
						type="search"
						bind:value={find}
						maxlength="200"
						placeholder={t('chapterMarks.search')}
						autocomplete="off"
						class="min-w-0 flex-1 border-0 bg-transparent p-0 text-[0.84375rem] text-fg outline-none placeholder:text-fg-faint focus:ring-0"
					/>
				</div>
			</div>
		</div>

		{#if view === 'tracks'}
			<p class="mt-3.5 max-w-3xl text-sm text-fg-muted">{t('chapterMarks.tracksHelp')}</p>
		{/if}

		{#if offersAll}
			<div
				class="mt-3.5 flex flex-wrap items-center gap-x-3 gap-y-2 rounded-md bg-surface-hover py-2 pr-2 pl-4"
			>
				<span class="font-bold tabular-nums">
					{t(view === 'tracks' ? 'chapterMarks.sureTracks' : 'chapterMarks.sure', {
						count: sureCount
					})}
				</span>
				<span class="min-w-0 flex-[1_1_16rem] text-sm text-fg-muted">
					{t('chapterMarks.sureHelp')}
				</span>
				<button
					type="button"
					onclick={repairAll}
					disabled={busy || (overview?.repairing ?? false)}
					class="inline-flex h-8.5 items-center rounded-md bg-accent px-3.5 text-sm font-bold text-accent-fg disabled:opacity-50"
				>
					{t(view === 'tracks' ? 'chapterMarks.replaceAll' : 'chapterMarks.repairAll')}
				</button>
			</div>
		{/if}
		{#if notice}
			<p class="mt-2 text-sm text-ok" role="status">{notice}</p>
		{/if}

		<div class="mt-3.5 rounded-lg border border-border">
			{#if problem}
				<p class="px-3.5 py-6 text-danger" role="alert">{problem}</p>
			{:else if items === null}
				<p class="px-3.5 py-6 text-fg-muted">{t('common.loading')}</p>
			{:else if items.length === 0}
				<p class="px-3.5 py-8 text-center text-fg-muted">{emptyText}</p>
			{:else}
				<ul class="divide-y divide-border">
					{#each items as item (item.library_item_id)}
						<ChapterRow {item} onchange={changed} />
					{/each}
				</ul>
				<div
					class="flex min-h-12.5 items-center gap-3 border-t border-border px-3.5 py-2 text-[0.8125rem] text-fg-muted"
				>
					<span class="flex-1 tabular-nums">
						{t('chapterMarks.shown', {
							shown: items.length,
							total: Math.max(total, items.length)
						})}
					</span>
					{#if items.length < total}
						<button
							type="button"
							disabled={loadingMore}
							onclick={loadMore}
							class="inline-flex h-7.5 items-center rounded-[5px] border border-border-strong px-3 text-[0.8125rem] font-bold text-fg hover:bg-surface-hover disabled:opacity-50"
						>
							{t('library.more')}
						</button>
					{/if}
				</div>
			{/if}
		</div>
	</section>
</div>
