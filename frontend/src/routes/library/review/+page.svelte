<script lang="ts">
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import LibraryCheckResult from '#lib/ai/LibraryCheckResult.svelte';
	import { nextToCheck } from '#lib/ai/libraryCheck.ts';
	import {
		askLibraryCheck,
		getAiTask,
		getAiUsage,
		isRunning,
		lastLibraryChecks,
		libraryCheckMax,
		type AiTask,
		type LibraryCheckAdvice
	} from '#lib/api/ai.ts';
	import {
		canPropose,
		moveCodes,
		planMoves,
		startMoves,
		type MoveCode,
		type MoveNote,
		type MovePlan
	} from '#lib/api/moves.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import {
		changedParts,
		checkLibrary,
		layoutCodes,
		listReview,
		setIgnored,
		type CheckStatus,
		type LayoutCode,
		type ReviewFilter,
		type ReviewFilterStatus,
		type ReviewItem,
		type ReviewSummary
	} from '#lib/api/review.ts';
	import type { UnmatchedItem } from '#lib/api/inventory.ts';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { formatRelative } from '#lib/format.ts';
	import { i18n, t, type MessageKey } from '#lib/i18n/index.svelte.ts';
	import UnmatchedRow from '#lib/library/UnmatchedRow.svelte';
	import { toneText, type Tone } from '#lib/wishes/labels.ts';
	import { ArrowLeft, ArrowRight, Layers, RefreshCw, Search, Sparkles } from '@lucide/svelte';
	import { onDestroy, onMount } from 'svelte';

	const PAGE = 100;
	const POLL_MS = 3000;

	const statusLabel: Record<CheckStatus, MessageKey> = {
		ok: 'review.status.ok',
		misplaced: 'review.status.misplaced',
		review: 'review.status.review',
		unidentified: 'review.status.unidentified'
	};
	const statusTone: Record<CheckStatus, Tone> = {
		ok: 'ok',
		misplaced: 'warn',
		review: 'danger',
		unidentified: 'muted'
	};
	const filterLabel: Record<ReviewFilterStatus, MessageKey> = {
		problems: 'review.filter.problems',
		misplaced: 'review.filter.misplaced',
		review: 'review.filter.review',
		unidentified: 'review.filter.unidentified',
		ok: 'review.filter.ok',
		ignored: 'review.filter.ignored',
		all: 'review.filter.all'
	};
	const sourceLabel: Record<string, MessageKey> = {
		catalog: 'review.source.catalog',
		metadata: 'review.source.metadata',
		audiobookshelf: 'review.source.audiobookshelf'
	};

	// "?status=unidentified" from the page of folders without a book.
	const asked = page.url.searchParams.get('status');
	let status = $state<ReviewFilterStatus>(
		asked && asked in filterLabel ? (asked as ReviewFilterStatus) : 'problems'
	);
	let code = $state<LayoutCode | ''>('');
	let newOnly = $state(false);
	let sureOnly = $state(false);
	let query = $state(page.url.searchParams.get('q') ?? '');

	let items = $state<ReviewItem[] | null>(null);
	let total = $state(0);
	let summary = $state<ReviewSummary | null>(null);
	let problem = $state<string | null>(null);
	let loadingMore = $state(false);
	let checking = $state(false);
	let busyItem = $state<number | null>(null);
	// A folder whose catalog book does not fit it (catalog_mismatch) is linked anew here.
	let relinking = $state<number | null>(null);

	// Sorting (UP-25): pick books, dry run, then move.
	let selected = $state<number[]>([]);
	let plan = $state<MovePlan | null>(null);
	let planning = $state(false);
	let starting = $state(false);
	let started = $state<number | null>(null);

	// AI check (UP-26): only suggestions, applied by hand.
	let aiConfigured = $state(false);
	let checks = $state<Record<number, AiTask<LibraryCheckAdvice>>>({});
	let asking = $state(false);
	let pollTimer: ReturnType<typeof setTimeout> | undefined;

	function filter(offset = 0): ReviewFilter {
		return {
			status,
			code: code || undefined,
			newOnly,
			sure: sureOnly ? true : undefined,
			q: query,
			limit: PAGE,
			offset
		};
	}

	function mismatched(item: ReviewItem): boolean {
		return item.findings.some((finding) => finding.code === 'catalog_mismatch');
	}

	/** The review item in the form the search for a catalog book takes. */
	function asUnmatched(item: ReviewItem): UnmatchedItem {
		const identity = item.identity;
		const language = identity?.language;
		return {
			id: item.library_item_id,
			path: item.path,
			title: identity?.title ?? null,
			authors: identity?.authors ?? [],
			series: identity?.series ? [{ name: identity.series, sequence: identity.position }] : [],
			language: language === 'de' || language === 'en' ? language : null,
			asin: null,
			lookup_failed: null,
			open_reason: null,
			other_language: false,
			abs_item_id: item.abs_item_id
		};
	}

	async function load(): Promise<void> {
		try {
			const page = await listReview(filter());
			items = page.items;
			total = page.total;
			summary = page.summary;
			problem = null;
			void loadChecks(page.items);
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	async function loadMore(): Promise<void> {
		if (!items) return;
		loadingMore = true;
		try {
			const page = await listReview(filter(items.length));
			const known = new Set(items.map((item) => item.library_item_id));
			const fresh = page.items.filter((item) => !known.has(item.library_item_id));
			items.push(...fresh);
			total = page.total;
			void loadChecks(fresh);
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			loadingMore = false;
		}
	}

	async function checkAgain(): Promise<void> {
		checking = true;
		try {
			await checkLibrary();
			await load();
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			checking = false;
		}
	}

	async function toggleIgnored(item: ReviewItem): Promise<void> {
		busyItem = item.library_item_id;
		try {
			await setIgnored(item.library_item_id, !item.ignored);
			await load();
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busyItem = null;
		}
	}

	async function loadChecks(shown: ReviewItem[]): Promise<void> {
		if (!aiConfigured || shown.length === 0) return;
		try {
			const last = await lastLibraryChecks(shown.map((item) => item.library_item_id));
			for (const [id, task] of Object.entries(last)) checks[Number(id)] = task;
			schedulePoll();
		} catch {
			// The list works without earlier checks.
		}
	}

	function schedulePoll(): void {
		clearTimeout(pollTimer);
		if (Object.values(checks).some(isRunning)) pollTimer = setTimeout(poll, POLL_MS);
	}

	async function poll(): Promise<void> {
		const running = Object.entries(checks).filter(([, task]) => isRunning(task));
		try {
			const fresh = await Promise.all(
				running.map(([, task]) => getAiTask<LibraryCheckAdvice>(task.id))
			);
			running.forEach(([id], index) => (checks[Number(id)] = fresh[index]));
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
		schedulePoll();
	}

	async function askCheck(ids: number[]): Promise<void> {
		if (ids.length === 0) return;
		asking = true;
		try {
			const tasks = await askLibraryCheck(ids);
			ids.forEach((id, index) => {
				if (tasks[index]) checks[id] = tasks[index];
			});
			problem = null;
			schedulePoll();
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			asking = false;
		}
	}

	async function afterAiChange(what: 'link' | 'position'): Promise<void> {
		// A link checks the library on the server; a new volume number does not.
		if (what === 'position') await checkLibrary();
		await load();
	}

	const runningChecks = $derived(Object.values(checks).filter(isRunning).length);

	const toCheck = $derived(
		nextToCheck(
			(items ?? []).map((item) => item.library_item_id),
			checks,
			libraryCheckMax
		)
	);

	const proposable = $derived((items ?? []).filter(canPropose));

	function toggleSelected(itemId: number): void {
		selected = selected.includes(itemId)
			? selected.filter((id) => id !== itemId)
			: [...selected, itemId];
		plan = null;
	}

	function selectSure(): void {
		const sure = proposable.filter((item) => item.sure).map((item) => item.library_item_id);
		selected = [...new Set([...selected, ...sure])];
		plan = null;
	}

	function selectNone(): void {
		selected = [];
		plan = null;
	}

	async function dryRun(): Promise<void> {
		planning = true;
		started = null;
		try {
			plan = await planMoves(selected);
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			planning = false;
		}
	}

	async function startRun(): Promise<void> {
		if (!plan) return;
		const ids = plan.steps.filter((step) => step.can_move).map((step) => step.library_item_id);
		starting = true;
		try {
			const run = await startMoves(ids);
			started = run.total;
			plan = null;
			selected = [];
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			starting = false;
		}
	}

	function noteText(note: MoveNote): string {
		if ((moveCodes as readonly string[]).includes(note.code)) {
			const text = t(`moves.code.${note.code as MoveCode}` as MessageKey);
			return note.detail ? `${text} (${note.detail})` : text;
		}
		return t(`moves.warning.${note.code}` as MessageKey, { detail: note.detail });
	}

	function isRunningCheck(itemId: number): boolean {
		const task = checks[itemId];
		return task !== undefined && isRunning(task);
	}

	function show(next: ReviewFilterStatus, onlySure = false): void {
		status = next;
		sureOnly = onlySure;
		code = '';
		void load();
	}

	function submit(event: SubmitEvent): void {
		event.preventDefault();
		void load();
	}

	onMount(async () => {
		try {
			aiConfigured = (await getAiUsage()).configured;
		} catch {
			// Without AI the page works as before.
			aiConfigured = false;
		}
		await load();
	});

	onDestroy(() => clearTimeout(pollTimer));

	const codesInUse = $derived(
		layoutCodes.filter((candidate) => (summary?.by_code[candidate] ?? 0) > 0)
	);

	function identityLine(item: ReviewItem): string {
		const identity = item.identity;
		if (!identity) return '';
		const series = identity.series
			? identity.position
				? `${identity.series} · ${t('review.position', { position: identity.position })}`
				: identity.series
			: '';
		return [identity.title, identity.authors.join(', '), series, identity.language?.toUpperCase()]
			.filter(Boolean)
			.join(' · ');
	}

	const inputClass = 'rounded-md border border-border bg-surface px-3 py-1.5 text-sm';
	const buttonClass =
		'rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken disabled:opacity-50';
	const primaryClass =
		'rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50';
	const tileClass =
		'grid gap-0.5 rounded-lg border border-border bg-surface-raised px-4 py-3 text-left hover:bg-surface-sunken';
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

<PageHeader title={t('review.title')}>
	{#snippet actions()}
		<button type="button" onclick={checkAgain} disabled={checking} class={buttonClass}>
			<span class="inline-flex items-center gap-2">
				<RefreshCw class={checking ? 'size-4 animate-spin' : 'size-4'} aria-hidden="true" />
				{checking ? t('review.checking') : t('review.check')}
			</span>
		</button>
	{/snippet}
</PageHeader>

<div class="flex max-w-5xl flex-col gap-4 uw:max-w-none">
	<p class="text-fg-muted">{t('review.help')}</p>

	{#if summary && summary.misplaced + summary.review > 0}
		<a
			href={resolve('/library/swipe')}
			class="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border border-accent bg-accent-soft px-4 py-3 hover:brightness-95"
		>
			<Layers class="size-5 shrink-0 text-accent" aria-hidden="true" />
			<span class="font-medium">{t('swipe.link')}</span>
			<span class="text-sm text-fg-muted">{t('swipe.linkHelp')}</span>
		</a>
	{/if}

	{#if summary}
		<p class="text-sm text-fg-muted">
			{#if summary.checked_at}
				{t('review.checkedAt', { when: formatRelative(summary.checked_at, i18n.locale) })} ·
				{t('review.checked', { count: summary.checked })}
			{:else}
				{t('review.neverChecked')}
			{/if}
		</p>
		<div class="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
			<button type="button" class={tileClass} onclick={() => show('ok')}>
				<span class="text-2xl font-semibold text-ok">{summary.ok}</span>
				<span class="text-sm text-fg-muted">{t('review.tile.ok')}</span>
			</button>
			<button type="button" class={tileClass} onclick={() => show('misplaced')}>
				<span class="text-2xl font-semibold text-warn">{summary.misplaced}</span>
				<span class="text-sm text-fg-muted">{t('review.tile.misplaced')}</span>
				<span class="text-xs text-fg-muted">{t('review.tile.sure', { count: summary.sure })}</span>
			</button>
			<button type="button" class={tileClass} onclick={() => show('review')}>
				<span class="text-2xl font-semibold text-danger">{summary.review}</span>
				<span class="text-sm text-fg-muted">{t('review.tile.review')}</span>
			</button>
			<button type="button" class={tileClass} onclick={() => show('unidentified')}>
				<span class="text-2xl font-semibold">{summary.unidentified}</span>
				<span class="text-sm text-fg-muted">{t('review.tile.unidentified')}</span>
			</button>
			<button type="button" class={tileClass} onclick={() => show('ignored')}>
				<span class="text-2xl font-semibold">{summary.ignored}</span>
				<span class="text-sm text-fg-muted">{t('review.tile.ignored')}</span>
			</button>
			<button
				type="button"
				class={tileClass}
				onclick={() => {
					newOnly = true;
					show('all');
				}}
			>
				<span class="text-2xl font-semibold">{summary.new}</span>
				<span class="text-sm text-fg-muted">{t('review.tile.new')}</span>
			</button>
		</div>
	{/if}

	<div class="flex flex-wrap items-center gap-2">
		<form onsubmit={submit} class="flex min-w-0 flex-1 basis-64 gap-2" role="search">
			<label class="sr-only" for="review-query">{t('review.search')}</label>
			<input
				id="review-query"
				type="search"
				bind:value={query}
				maxlength="200"
				placeholder={t('review.search')}
				autocomplete="off"
				class={[inputClass, 'min-w-0 flex-1']}
			/>
			<button
				type="submit"
				aria-label={t('catalog.search')}
				class="rounded-md border border-border px-3 py-1.5 text-fg-muted hover:bg-surface-sunken hover:text-fg"
			>
				<Search class="size-4" aria-hidden="true" />
			</button>
		</form>
		<label class="sr-only" for="review-status">{t('review.filter.status')}</label>
		<select
			id="review-status"
			bind:value={status}
			onchange={() => load()}
			class={[inputClass, 'max-w-full min-w-0 sm:max-w-xs']}
		>
			{#each Object.keys(filterLabel) as ReviewFilterStatus[] as choice (choice)}
				<option value={choice}>{t(filterLabel[choice])}</option>
			{/each}
		</select>
		<label class="sr-only" for="review-code">{t('review.filter.code')}</label>
		<select
			id="review-code"
			bind:value={code}
			onchange={() => load()}
			class={[inputClass, 'max-w-full min-w-0 sm:max-w-xs']}
		>
			<option value="">{t('review.filter.codeAll')}</option>
			{#each codesInUse as choice (choice)}
				<option value={choice}>
					{t(`review.code.${choice}` as MessageKey)} ({summary?.by_code[choice] ?? 0})
				</option>
			{/each}
		</select>
		<label class="flex shrink-0 items-center gap-2 text-sm">
			<input
				type="checkbox"
				bind:checked={newOnly}
				onchange={() => load()}
				class="size-4 accent-accent"
			/>
			{t('review.filter.new')}
		</label>
		<label class="flex shrink-0 items-center gap-2 text-sm">
			<input
				type="checkbox"
				bind:checked={sureOnly}
				onchange={() => load()}
				class="size-4 accent-accent"
			/>
			{t('review.filter.sure')}
		</label>
	</div>

	{#if aiConfigured && items && items.length > 0}
		<div
			class="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border border-border bg-surface-raised px-4 py-2 text-sm"
		>
			<button
				type="button"
				onclick={() => askCheck(toCheck)}
				disabled={asking || toCheck.length === 0}
				class={[buttonClass, 'inline-flex shrink-0 items-center gap-1.5']}
			>
				<Sparkles class="size-4" aria-hidden="true" />
				{t('libraryCheck.askNext', { count: toCheck.length || libraryCheckMax })}
			</button>
			<p class="min-w-0 flex-1 basis-64 text-xs text-fg-muted">
				{#if runningChecks > 0}
					{t('libraryCheck.queued', { count: runningChecks })}
				{:else if toCheck.length === 0}
					{t('libraryCheck.allChecked')}
				{:else}
					{t('libraryCheck.help')}
				{/if}
			</p>
		</div>
	{/if}

	{#if proposable.length > 0 || selected.length > 0}
		<div
			class="flex flex-wrap items-center gap-2 rounded-lg border border-border bg-surface-raised px-4 py-2 text-sm"
		>
			<span class="text-fg-muted">{t('moves.selected', { count: selected.length })}</span>
			<button type="button" onclick={selectSure} class={buttonClass}>
				{t('moves.selectSure')}
			</button>
			<button
				type="button"
				onclick={selectNone}
				disabled={selected.length === 0}
				class={buttonClass}
			>
				{t('moves.selectNone')}
			</button>
			<button
				type="button"
				onclick={dryRun}
				disabled={selected.length === 0 || planning}
				class={primaryClass}
			>
				{planning ? t('moves.dryRunning') : t('moves.dryRun')}
			</button>
			<a href={resolve('/library/moves')} class="ml-auto link">
				{t('moves.link')}
			</a>
		</div>
	{/if}

	{#if started !== null}
		<p class="text-ok" role="status">
			{t('moves.started', { count: started })}
			<a href={resolve('/library/moves')} class="link">
				{t('moves.showRun')}
			</a>
		</p>
	{/if}

	{#if plan}
		<section
			class="grid gap-3 rounded-lg border border-accent bg-surface-raised p-4"
			aria-labelledby="plan-title"
		>
			<h2 id="plan-title" class="font-semibold">{t('moves.plan.title')}</h2>
			<p class="text-sm">
				{t('moves.plan.help')}
				{t('moves.plan.summary', { movable: plan.movable, total: plan.steps.length })}
			</p>
			<p class="text-xs text-fg-muted">{t('moves.help')}</p>
			<ul class="divide-y divide-border">
				{#each plan.steps as step (step.library_item_id)}
					<li class="grid gap-1 py-2 text-sm">
						<span class={['text-xs font-medium', step.can_move ? 'text-ok' : 'text-danger']}>
							{step.can_move ? t('moves.plan.ok') : t('moves.plan.refused')}
							{#if step.files > 0}
								<span class="font-normal text-fg-muted">
									· {t('moves.plan.files', { count: step.files })}
								</span>
							{/if}
						</span>
						<span class="break-all">{step.source}</span>
						{#if step.target && step.target !== step.source}
							<span class="break-all">
								<ArrowRight class="inline size-3" aria-hidden="true" />
								{step.target}
							</span>
						{/if}
						{#if step.create.length > 0}
							<span class="text-xs break-all text-fg-muted">
								{t('moves.plan.create', { folders: step.create.join(', ') })}
							</span>
						{/if}
						{#each step.problems as note, index (index)}
							<span class="text-xs break-words text-danger">{noteText(note)}</span>
						{/each}
						{#each step.warnings as note, index (index)}
							<span class="text-xs break-words text-warn">{noteText(note)}</span>
						{/each}
					</li>
				{/each}
			</ul>
			<div class="flex flex-wrap gap-2">
				<button
					type="button"
					onclick={startRun}
					disabled={plan.movable === 0 || starting}
					class={primaryClass}
				>
					{starting ? t('moves.plan.starting') : t('moves.plan.start', { count: plan.movable })}
				</button>
				<button type="button" onclick={() => (plan = null)} class={buttonClass}>
					{t('moves.plan.cancel')}
				</button>
			</div>
		</section>
	{/if}

	{#if problem}
		<p class="text-danger" role="alert">{problem}</p>
	{/if}
	{#if items === null}
		{#if !problem}<p class="text-fg-muted">{t('common.loading')}</p>{/if}
	{:else if items.length === 0}
		<p class="rounded-lg border border-dashed border-border px-4 py-8 text-center text-fg-muted">
			{status === 'problems' && !code && !newOnly && !sureOnly && !query.trim()
				? t('review.empty')
				: t('review.emptyFiltered')}
		</p>
	{:else}
		<p class="text-sm text-fg-muted">{t('review.count', { count: total })}</p>
		<ul class="uw-rows divide-y divide-border rounded-lg border border-border bg-surface-raised">
			{#each items as item (item.library_item_id)}
				<li class="grid gap-2 px-4 py-3 text-sm">
					<div class="flex flex-wrap items-center gap-x-3 gap-y-1">
						{#if canPropose(item)}
							<input
								type="checkbox"
								checked={selected.includes(item.library_item_id)}
								onchange={() => toggleSelected(item.library_item_id)}
								aria-label={t('moves.select')}
								title={t('moves.select')}
								class="size-4 accent-accent"
							/>
						{/if}
						<span class={['font-medium', toneText[statusTone[item.status]]]}>
							{t(statusLabel[item.status])}
						</span>
						{#if item.status === 'misplaced'}
							<span class={['text-xs', item.sure ? 'text-ok' : 'text-warn']}>
								{item.sure ? t('review.sure') : t('review.unsure')}
							</span>
						{/if}
						{#if item.new}
							<span class="rounded bg-accent-soft px-1.5 text-xs">{t('review.new')}</span>
						{/if}
						{#if item.approved}
							<span class="rounded bg-accent-soft px-1.5 text-xs">{t('review.approved')}</span>
						{/if}
						{#if item.managed}
							<span class="text-xs text-fg-muted">{t('review.managed')}</span>
						{/if}
						{#if item.ignored && item.ignored_by}
							<span class="text-xs text-fg-muted">
								{t('review.ignoredBy', { name: item.ignored_by })}
							</span>
						{/if}
					</div>

					<div class="grid gap-1">
						<p class="flex gap-2">
							<span class="w-10 shrink-0 text-xs text-fg-muted">{t('review.now')}</span>
							<span class="min-w-0 break-all">{item.path}</span>
						</p>
						{#if item.expected_path && item.expected_path !== item.path}
							<p class="flex gap-2">
								<span class="w-10 shrink-0 text-xs text-fg-muted">
									<ArrowRight class="inline size-3" aria-hidden="true" />
									{t('review.target')}
								</span>
								<span class="min-w-0 break-all">
									{#each changedParts(item.path, item.expected_path) as piece, index (index)}
										{#if index > 0}<span class="text-fg-muted">/</span>{/if}<span
											class={piece.changed ? 'font-medium text-accent' : ''}>{piece.part}</span
										>
									{/each}
								</span>
							</p>
						{:else if !item.expected_path && item.status !== 'unidentified'}
							<p class="text-xs text-fg-muted">{t('review.noTarget')}</p>
						{/if}
					</div>

					{#if item.findings.length > 0}
						<ul class="grid gap-0.5 pl-4">
							{#each item.findings as finding, index (index)}
								<li class="list-disc break-words">
									{t(`review.code.${finding.code}` as MessageKey)}
									{#if finding.detail}
										<span class="break-all text-fg-muted">({finding.detail})</span>
									{/if}
								</li>
							{/each}
						</ul>
					{/if}

					{#if item.identity}
						<p class="text-xs break-words text-fg-muted">
							{t('review.identity', { source: t(sourceLabel[item.identity.source]) })}:
							{identityLine(item)}
						</p>
					{/if}

					<div class="flex flex-wrap gap-2">
						{#if item.status !== 'ok' || item.ignored}
							<button
								type="button"
								onclick={() => toggleIgnored(item)}
								disabled={busyItem === item.library_item_id}
								class={buttonClass}
							>
								{item.ignored ? t('review.unignore') : t('review.ignore')}
							</button>
						{/if}
						{#if mismatched(item)}
							<button
								type="button"
								onclick={() =>
									(relinking = relinking === item.library_item_id ? null : item.library_item_id)}
								aria-expanded={relinking === item.library_item_id}
								class={[buttonClass, 'text-accent']}
							>
								{t('review.relink')}
							</button>
						{:else if item.status === 'unidentified'}
							<a href={resolve('/library/unmatched')} class={[buttonClass, 'text-accent']}>
								{t('review.linkByHand')}
							</a>
						{/if}
						{#if aiConfigured}
							<button
								type="button"
								onclick={() => askCheck([item.library_item_id])}
								disabled={asking || isRunningCheck(item.library_item_id)}
								class={[buttonClass, 'inline-flex items-center gap-1.5']}
							>
								<Sparkles class="size-4" aria-hidden="true" />
								{checks[item.library_item_id] ? t('libraryCheck.askAgain') : t('libraryCheck.ask')}
							</button>
						{/if}
					</div>

					{#if relinking === item.library_item_id}
						<ul class="rounded-md border border-border">
							<UnmatchedRow
								item={asUnmatched(item)}
								trashable={false}
								onlinked={() => void load()}
							/>
						</ul>
					{/if}

					{#if checks[item.library_item_id]}
						<LibraryCheckResult task={checks[item.library_item_id]} onchanged={afterAiChange} />
					{/if}
				</li>
			{/each}
		</ul>
		{#if items.length < total}
			<button
				type="button"
				onclick={loadMore}
				disabled={loadingMore}
				class={['self-start', buttonClass]}
			>
				{t('library.more')}
			</button>
		{/if}
	{/if}
</div>
