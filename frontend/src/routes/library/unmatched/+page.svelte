<script lang="ts">
	import { resolve } from '$app/paths';
	import {
		getLookupState,
		listTrash,
		listUnmatched,
		lookUpAll,
		restoreItem,
		type LookupState,
		type TrashedItem,
		type UnmatchedItem
	} from '#lib/api/inventory.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import UnmatchedRow from '#lib/library/UnmatchedRow.svelte';
	import { ArrowLeft, RefreshCw, Sparkles, Trash2 } from '@lucide/svelte';
	import { onDestroy, onMount } from 'svelte';

	const PAGE = 100;
	const POLL_MS = 4000;
	// The AI takes its time with each folder.
	const AI_POLL_MS = 15000;

	// Linking the folders in the background: ASINs and searches at Audible, then the AI.
	let lookup = $state<LookupState | null>(null);
	let starting = $state(false);
	let lookupProblem = $state<string | null>(null);
	let pollTimer: ReturnType<typeof setTimeout> | undefined;

	let items = $state<UnmatchedItem[] | null>(null);
	let more = $state(false);
	let loadingMore = $state(false);
	let problem = $state<string | null>(null);
	let otherOnly = $state(false);

	// Trash of the library: folders put away by hand, can be brought back.
	let trash = $state<TrashedItem[]>([]);
	let restoring = $state<number | null>(null);
	let restored = $state<string | null>(null);
	let putAway = $state<string | null>(null);
	let trashProblem = $state<string | null>(null);

	async function load(): Promise<void> {
		try {
			const loaded = await listUnmatched(PAGE, 0, otherOnly);
			items = loaded;
			more = loaded.length === PAGE;
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	// Linked folders stay in the list (with their result) until the page is loaded again, so
	// the next page starts where this one ended in the backend's order.
	async function loadMore(): Promise<void> {
		if (!items) return;
		loadingMore = true;
		try {
			const loaded = await listUnmatched(PAGE, items.length, otherOnly);
			const known = new Set(items.map((item) => item.id));
			items.push(...loaded.filter((item) => !known.has(item.id)));
			more = loaded.length === PAGE;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			loadingMore = false;
		}
	}

	async function loadTrash(): Promise<void> {
		try {
			trash = await listTrash();
			trashProblem = null;
		} catch (cause) {
			trashProblem = problemOf(cause).message ?? t('error.network');
		}
	}

	function trashed(item: UnmatchedItem): void {
		items = (items ?? []).filter((other) => other.id !== item.id);
		restored = null;
		putAway = item.path;
		void loadTrash();
	}

	async function restore(entry: TrashedItem): Promise<void> {
		restoring = entry.id;
		trashProblem = null;
		restored = null;
		putAway = null;
		try {
			await restoreItem(entry.id);
			restored = entry.path;
			trash = trash.filter((other) => other.id !== entry.id);
			await load();
		} catch (cause) {
			trashProblem = problemOf(cause).message ?? t('error.network');
		} finally {
			restoring = null;
		}
	}

	function poll(): void {
		clearTimeout(pollTimer);
		if (!lookup?.running && !lookup?.ai_running) return;
		pollTimer = setTimeout(() => void loadLookup(), lookup.running ? POLL_MS : AI_POLL_MS);
	}

	async function loadLookup(): Promise<void> {
		const before = lookup;
		try {
			lookup = await getLookupState();
			lookupProblem = null;
		} catch (cause) {
			lookupProblem = problemOf(cause).message ?? t('error.network');
			return;
		}
		poll();
		// Done with a step: linked folders leave the list.
		if ((before?.running && !lookup.running) || (before?.ai_running && !lookup.ai_running)) {
			await load();
		}
	}

	async function startLookup(): Promise<void> {
		starting = true;
		lookupProblem = null;
		try {
			lookup = await lookUpAll(true);
			poll();
		} catch (cause) {
			lookupProblem = problemOf(cause).message ?? t('error.network');
		} finally {
			starting = false;
		}
	}

	// The review page opens with its filter on folders it could not identify.
	const unidentifiedLink = resolve(
		`/library/review?${new URLSearchParams({ status: 'unidentified' })}`
	);
	const toLookUp = $derived(lookup ? lookup.pending + lookup.failed : 0);
	// What the button would work on.
	const toDo = $derived(lookup?.auto_match ? lookup.open : toLookUp);

	onMount(() => {
		void load();
		void loadLookup();
		void loadTrash();
	});

	onDestroy(() => clearTimeout(pollTimer));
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

<PageHeader title={t('unmatched.title')} />

<div class="flex max-w-4xl flex-col gap-4 uw:max-w-none">
	<p class="text-fg-muted">{t('unmatched.help')}</p>

	{#if lookup && (lookup.running || lookup.ai_running || toDo > 0 || lookup.last)}
		<section
			class="flex flex-col gap-2 rounded-lg border border-border bg-surface-raised px-4 py-3 text-sm"
			aria-live="polite"
		>
			<div class="flex flex-wrap items-center gap-x-3 gap-y-2">
				<button
					type="button"
					onclick={startLookup}
					disabled={starting || lookup.running || toDo === 0}
					class="inline-flex shrink-0 items-center gap-1.5 rounded-md bg-accent px-3 py-1.5 font-medium text-accent-fg disabled:opacity-50"
				>
					<RefreshCw class={lookup.running ? 'size-4 animate-spin' : 'size-4'} aria-hidden="true" />
					{#if lookup.running}
						{t('unmatched.lookup.running')}
					{:else}
						{lookup.auto_match ? t('unmatched.lookup.startAll') : t('unmatched.lookup.start')}
					{/if}
				</button>
				<p class="min-w-0 flex-1 basis-64 text-fg-muted">
					{#if lookup.running}
						{lookup.auto_match
							? t('unmatched.lookup.runningAllHelp')
							: t('unmatched.lookup.runningHelp')}
					{:else if lookup.ai_running}
						{t('unmatched.lookup.aiRunning')}
					{:else if toLookUp > 0}
						{t('unmatched.lookup.waiting', { pending: lookup.pending, failed: lookup.failed })}
					{:else if lookup.auto_match}
						{t('unmatched.lookup.autoIdle')}
					{:else}
						{t('unmatched.lookup.nothing')}
					{/if}
				</p>
			</div>
			{#if lookup.last}
				<p class="text-xs text-fg-muted">
					{t('unmatched.lookup.last', {
						looked_up: lookup.last.looked_up,
						linked: lookup.last.linked
					})}
					{#if lookup.last.finished_at}
						· {formatRelative(lookup.last.finished_at, i18n.locale)}
					{/if}
				</p>
				{#if lookup.last.stopped}
					<p class="text-xs text-warn">
						{t('unmatched.lookup.stopped', { reason: lookup.last.stopped })}
					</p>
				{/if}
			{/if}
			<p class="flex items-start gap-1.5 text-xs text-fg-muted">
				<Sparkles class="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
				<span>
					{lookup.auto_match ? t('unmatched.lookup.aiRest') : t('unmatched.lookup.aiHint')}
					<a href={unidentifiedLink} class="link">{t('unmatched.lookup.aiLink')}</a>
				</span>
			</p>
			{#if lookupProblem}
				<p class="text-danger" role="alert">{lookupProblem}</p>
			{/if}
		</section>
	{/if}
	<label class="flex items-center gap-2 self-start text-sm">
		<input
			type="checkbox"
			bind:checked={otherOnly}
			onchange={() => load()}
			class="size-4 accent-accent"
		/>
		{t('unmatched.filter.otherLanguage')}
	</label>

	{#if problem}
		<p class="text-danger" role="alert">{problem}</p>
	{:else if items === null}
		<p class="text-fg-muted">{t('common.loading')}</p>
	{:else if items.length === 0}
		<p class="rounded-lg border border-dashed border-border px-4 py-8 text-center text-fg-muted">
			{otherOnly ? t('unmatched.emptyOther') : t('unmatched.empty')}
		</p>
	{:else}
		<ul class="uw-rows divide-y divide-border rounded-lg border border-border bg-surface-raised">
			{#each items as item (item.id)}
				<UnmatchedRow {item} ontrashed={() => trashed(item)} />
			{/each}
		</ul>
		{#if more}
			<button
				type="button"
				onclick={loadMore}
				disabled={loadingMore}
				class="self-start rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken disabled:opacity-50"
			>
				{t('library.more')}
			</button>
		{/if}
	{/if}

	{#if putAway}
		<p class="text-sm text-ok" role="status">{t('unmatched.trash.done', { path: putAway })}</p>
	{/if}
	{#if restored}
		<p class="text-sm text-ok" role="status">{t('unmatched.trash.restored', { path: restored })}</p>
	{/if}
	{#if trash.length > 0}
		<details class="rounded-lg border border-border bg-surface-raised px-4 py-3">
			<summary class="flex cursor-pointer items-center gap-2 font-medium">
				<Trash2 class="size-4 text-fg-muted" aria-hidden="true" />
				{t('unmatched.trash.title', { count: trash.length })}
			</summary>
			<p class="mt-2 text-sm text-fg-muted">
				{t('unmatched.trash.help', { folder: '.audioarr-papierkorb' })}
			</p>
			<ul class="mt-2 divide-y divide-border">
				{#each trash as entry (entry.id)}
					<li class="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
						<div class="grid min-w-0 flex-1 basis-64 gap-0.5">
							<span class="font-mono text-sm break-all">{entry.path}</span>
							<span class="text-xs text-fg-muted">
								{#if entry.title}{entry.title} ·
								{/if}
								{#if entry.trashed_at}
									{t('unmatched.trash.when', {
										when: formatRelative(entry.trashed_at, i18n.locale),
										by: entry.trashed_by ?? '?'
									})}
								{/if}
							</span>
						</div>
						<button
							type="button"
							onclick={() => restore(entry)}
							disabled={restoring !== null}
							class="rounded-md border border-border px-3 py-1 text-sm hover:bg-surface-sunken disabled:opacity-50"
						>
							{t('unmatched.trash.restore')}
						</button>
					</li>
				{/each}
			</ul>
		</details>
	{/if}
	{#if trashProblem}
		<p class="text-danger" role="alert">{trashProblem}</p>
	{/if}
</div>
