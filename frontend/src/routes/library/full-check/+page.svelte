<script lang="ts">
	import { resolve } from '$app/paths';
	import LibraryCheckResult from '#lib/ai/LibraryCheckResult.svelte';
	import { lastLibraryChecks, type AiTask, type LibraryCheckAdvice } from '#lib/api/ai.ts';
	import {
		cancelFullCheck,
		fullCheckCodes,
		getFullCheck,
		startFullCheck,
		type FullCheck,
		type FullCheckBook,
		type FullCheckFinding
	} from '#lib/api/fullCheck.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { checkLibrary } from '#lib/api/review.ts';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { formatRelative } from '#lib/format.ts';
	import { i18n, t, type MessageKey } from '#lib/i18n/index.svelte.ts';
	import {
		codeLabel,
		destinationsOf,
		estimate,
		filterBooks,
		hasAdvice,
		seriousCodes,
		type Destination,
		type Filter
	} from '#lib/library/fullCheck.ts';
	import { ArrowLeft, ArrowRight, ListChecks, Square, Sparkles } from '@lucide/svelte';
	import { onDestroy, onMount } from 'svelte';

	const POLL_MS = 4000;
	const SHOWN = 100;

	let check = $state<FullCheck | null>(null);
	let problem = $state<string | null>(null);
	let busy = $state(false);
	let filter = $state<Filter>(null);
	let shown = $state(SHOWN);
	/** What the model said about an opened book; `null`: nothing stored. */
	let advice = $state<Record<number, AiTask<LibraryCheckAdvice> | null>>({});
	let timer: ReturnType<typeof setTimeout> | undefined;
	let gone = false;

	async function load(): Promise<void> {
		clearTimeout(timer);
		try {
			check = await getFullCheck();
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
		if (!gone && check?.state === 'running') timer = setTimeout(load, POLL_MS);
	}

	async function act(run: () => Promise<FullCheck>): Promise<void> {
		busy = true;
		problem = null;
		try {
			check = await run();
			filter = null;
			advice = {};
			await load();
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	async function toggle(book: FullCheckBook): Promise<void> {
		const id = book.library_item_id;
		if (advice[id] !== undefined) {
			delete advice[id];
			return;
		}
		try {
			const found = await lastLibraryChecks([id]);
			advice[id] = found[String(id)] ?? null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	/** Linked anew or a number taken over: the library is checked again, then the overview. */
	async function changed(): Promise<void> {
		await checkLibrary();
		await load();
	}

	onMount(load);
	onDestroy(() => {
		gone = true;
		clearTimeout(timer);
	});

	const running = $derived(check?.state === 'running');
	const report = $derived(check?.report ?? null);
	const books = $derived(report ? filterBooks(report.books, filter) : []);
	const cost = $derived(check ? estimate(check) : null);
	const percent = $derived(
		check && check.total > 0 ? Math.round((check.done / check.total) * 100) : 0
	);
	const number = $derived(new Intl.NumberFormat(i18n.locale));

	const note = $derived.by(() => {
		if (!check) return undefined;
		if (check.finished_at && check.state !== 'running')
			return t('fullCheck.finishedAt', { when: formatRelative(check.finished_at, i18n.locale) });
		if (check.started_at)
			return t('fullCheck.startedAt', { when: formatRelative(check.started_at, i18n.locale) });
		return t('fullCheck.never');
	});

	/** The one line that answers the question, and how loud it is. */
	const verdict = $derived.by(() => {
		if (!check || !report || check.state === 'never' || check.state === 'failed') return null;
		const flagged = report.flagged;
		if (check.state !== 'done') {
			if (report.checked + report.failed === 0) return null;
			return flagged > 0
				? { text: t('fullCheck.result.soFar', { count: flagged }), tone: 'bg-warn' }
				: { text: t('fullCheck.result.fineSoFar'), tone: 'bg-ok' };
		}
		if (flagged > 0)
			return {
				text: t('fullCheck.result.flagged', { count: flagged, total: check.total }),
				tone: 'bg-warn'
			};
		return report.failed > 0
			? { text: t('fullCheck.result.unchecked'), tone: 'bg-warn' }
			: { text: t('fullCheck.result.fine'), tone: 'bg-ok' };
	});

	const chips = $derived.by(() => {
		if (!report) return [];
		const found = fullCheckCodes.flatMap((code) => {
			const count = report.by_code[code] ?? 0;
			return count > 0 ? [{ value: code as Filter, label: t(codeLabel[code]), count }] : [];
		});
		if (report.failed > 0)
			found.push({ value: 'failed', label: t('fullCheck.filter.failed'), count: report.failed });
		return found;
	});

	function detailOf(finding: FullCheckFinding): string {
		if (finding.code === 'chapters') {
			return finding.reasons
				.map((reason) => t(`fullCheck.chapters.${reason}` as MessageKey))
				.join(', ');
		}
		if (finding.code === 'sorting') {
			const reasons = finding.reasons
				.map((reason) => t(`review.code.${reason}` as MessageKey))
				.join(', ');
			return finding.detail ? `${reasons} → ${finding.detail}` : reasons;
		}
		return finding.detail ?? '';
	}

	function address(destination: Destination, book: FullCheckBook): string {
		const query = encodeURIComponent(book.path);
		switch (destination) {
			case 'sorting':
				return resolve(`/library/review?status=all&q=${query}`);
			case 'chapters':
				return resolve(`/library/chapters?view=all&q=${query}`);
			case 'duplicates':
				return resolve('/library/duplicates');
			case 'unmatched':
				return resolve('/library/unmatched');
		}
	}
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

<PageHeader title={t('fullCheck.title')} {note}>
	{#snippet actions()}
		{#if running}
			<button
				type="button"
				onclick={() => act(cancelFullCheck)}
				disabled={busy}
				class="inline-flex h-9.5 items-center gap-2 rounded-md border border-border-strong px-4 text-sm font-bold hover:bg-surface-hover disabled:opacity-50"
			>
				<Square class="size-4" aria-hidden="true" />
				{t('fullCheck.cancel')}
			</button>
		{:else if check}
			<button
				type="button"
				onclick={() => act(startFullCheck)}
				disabled={busy || !check.configured || check.books === 0}
				class="inline-flex h-9.5 items-center gap-2 rounded-md bg-accent px-4 text-sm font-bold text-accent-fg disabled:opacity-50"
			>
				<ListChecks class="size-4" aria-hidden="true" />
				{t(check.state === 'never' ? 'fullCheck.start' : 'fullCheck.startAgain')}
			</button>
		{/if}
	{/snippet}
</PageHeader>

<div class="flex max-w-4xl flex-col gap-4 uw:max-w-none">
	<p class="max-w-3xl text-fg-muted">{t('fullCheck.help')}</p>

	{#if problem}
		<p class="text-sm break-words text-danger" role="alert">{problem}</p>
	{/if}

	{#if check}
		{#if !check.configured}
			<p class="text-sm text-warn">
				{t('fullCheck.notConfigured')}
				<a href={resolve('/settings/ai')} class="link">{t('fullCheck.aiSettings')}</a>
			</p>
		{:else if check.books === 0}
			<p class="text-sm text-fg-muted">{t('fullCheck.noBooks')}</p>
		{:else if !running && cost}
			<p class="max-w-3xl text-sm text-fg-muted">
				{t('fullCheck.estimate', { books: check.books, tokens: number.format(cost.tokens) })}
				{#if cost.waits && check.max_tokens_per_day !== null}
					<span class="text-warn">
						{t('fullCheck.estimate.waits', {
							limit: number.format(check.max_tokens_per_day)
						})}
					</span>
					<a href={resolve('/settings/ai')} class="link">{t('fullCheck.aiSettings')}</a>
				{/if}
			</p>
		{/if}

		{#if running}
			<section class="grid gap-2 rounded-lg border border-border bg-surface-raised px-4 py-3">
				<p class="font-semibold tabular-nums" role="status">
					{check.phase === 'reading'
						? t('fullCheck.phase.reading')
						: t('fullCheck.progress', { done: check.done, total: check.total })}
				</p>
				<div
					class="h-2 overflow-hidden rounded-full bg-surface-sunken"
					role="progressbar"
					aria-label={t('fullCheck.title')}
					aria-valuemin="0"
					aria-valuemax="100"
					aria-valuenow={percent}
				>
					<div class="h-full rounded-full bg-accent" style:width="{percent}%"></div>
				</div>
				{#if check.phase && check.phase !== 'reading'}
					<p
						class={[
							'text-sm break-words',
							check.phase === 'checking' ? 'text-fg-muted' : 'text-warn'
						]}
					>
						{t(`fullCheck.phase.${check.phase}`, { note: check.note ?? '' })}
					</p>
				{/if}
			</section>
		{:else if check.state === 'cancelled'}
			<p class="text-sm text-fg-muted">
				{t('fullCheck.cancelled', { done: check.done, total: check.total })}
			</p>
		{:else if check.state === 'failed'}
			<p class="text-sm break-words text-danger" role="alert">
				{t('fullCheck.failed', { error: check.note ?? '' })}
			</p>
		{/if}

		{#if verdict && report}
			<section class="grid gap-1 rounded-lg border border-border bg-surface-raised px-4 py-4">
				<h2 class="flex items-center gap-2.5 text-lg font-bold" role="status">
					<span class={['size-2.5 shrink-0 rounded-full', verdict.tone]} aria-hidden="true"></span>
					{verdict.text}
				</h2>
				<p class="text-sm text-fg-muted">
					{[
						t('fullCheck.counts', { fine: report.fine }),
						report.failed > 0 ? t('fullCheck.counts.failed', { count: report.failed }) : null,
						report.linked > 0 ? t('fullCheck.counts.linked', { count: report.linked }) : null
					]
						.filter(Boolean)
						.join(' · ')}
				</p>
			</section>
		{/if}

		{#if report && report.books.length > 0}
			<div class="flex flex-wrap gap-2" role="group" aria-label={t('fullCheck.filter')}>
				{#each [{ value: null, label: t('fullCheck.filter.all'), count: report.books.length }, ...chips] as chip (chip.value ?? 'all')}
					<button
						type="button"
						onclick={() => {
							filter = chip.value;
							shown = SHOWN;
						}}
						aria-pressed={filter === chip.value}
						class={[
							'inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-sm font-medium',
							filter === chip.value
								? 'border-fg bg-surface-sunken text-fg'
								: 'border-border text-fg-muted hover:text-fg'
						]}
					>
						{chip.label}
						<span class="text-xs text-fg-faint tabular-nums">{chip.count}</span>
					</button>
				{/each}
			</div>

			<ul
				class="uw-rows divide-y divide-border rounded-lg border border-border bg-surface-raised"
				aria-label={t('fullCheck.books')}
			>
				{#each books.slice(0, shown) as book (book.library_item_id)}
					<li class="grid min-w-0 grid-cols-[minmax(0,1fr)] content-start gap-2 px-4 py-3">
						<div class="min-w-0">
							<h3 class="font-semibold wrap-anywhere">{book.title}</h3>
							<p class="text-xs wrap-anywhere text-fg-faint">{book.path}</p>
						</div>
						<ul class="grid gap-1 text-sm">
							{#each book.findings as finding, index (index)}
								<li class="wrap-anywhere">
									<span
										class={[
											'font-semibold',
											seriousCodes.has(finding.code) ? 'text-danger' : 'text-warn'
										]}
									>
										{t(codeLabel[finding.code])}
									</span>
									{#if detailOf(finding)}
										<span class="text-fg-muted">· {detailOf(finding)}</span>
									{/if}
								</li>
							{/each}
							{#if book.error}
								<li class="wrap-anywhere text-danger">
									{t('fullCheck.error', { error: book.error })}
								</li>
							{/if}
						</ul>
						<div class="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
							{#if hasAdvice(book)}
								<button
									type="button"
									onclick={() => toggle(book)}
									aria-expanded={advice[book.library_item_id] !== undefined}
									class="inline-flex items-center gap-1.5 font-medium text-fg-muted hover:text-fg"
								>
									<Sparkles class="size-4" aria-hidden="true" />
									{t('fullCheck.details')}
								</button>
							{/if}
							{#each destinationsOf(book) as destination (destination)}
								<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -->
								<a href={address(destination, book)} class="inline-flex items-center gap-1 link">
									{t(`fullCheck.go.${destination}`)}
									<ArrowRight class="size-3.5" aria-hidden="true" />
								</a>
							{/each}
						</div>
						{#if advice[book.library_item_id] !== undefined}
							{@const task = advice[book.library_item_id]}
							{#if task}
								<LibraryCheckResult {task} onchanged={changed} />
							{:else}
								<p class="text-sm text-fg-muted">{t('fullCheck.detailsNone')}</p>
							{/if}
						{/if}
					</li>
				{/each}
			</ul>
			{#if books.length > shown}
				<button
					type="button"
					onclick={() => (shown += SHOWN)}
					class="justify-self-start rounded-md border border-border px-4 py-1.5 text-sm font-medium hover:bg-surface-sunken"
				>
					{t('library.more')}
				</button>
			{/if}
		{/if}
	{/if}
</div>
