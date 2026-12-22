<script lang="ts">
	import { resolve } from '$app/paths';
	import {
		isActive,
		listDownloads,
		listHistory,
		type Download,
		type HistoryEvent
	} from '#lib/api/activity.ts';
	import { listBlocks, type Block } from '#lib/api/blocklist.ts';
	import { listImports, runningImportStatuses, type ImportJob } from '#lib/api/imports.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import BlockList from '#lib/activity/BlockList.svelte';
	import DownloadRow from '#lib/activity/DownloadRow.svelte';
	import HistoryList from '#lib/activity/HistoryList.svelte';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import ImportCard from '#lib/imports/ImportCard.svelte';
	import { t, type MessageKey } from '#lib/i18n/index.svelte.ts';
	import { reloadOnLive } from '#lib/live.ts';
	import { FolderSearch } from '@lucide/svelte';

	const PAGE = 50;

	let includeRemoved = $state(false);
	let downloads = $state<Download[] | null>(null);
	let downloadProblem = $state<string | null>(null);

	let imports = $state<ImportJob[] | null>(null);
	let importProblem = $state<string | null>(null);
	let blocks = $state<Block[] | null>(null);
	let blockProblem = $state<string | null>(null);

	const kinds = [
		{ value: '', label: 'activity.kind.all' },
		{ value: 'wish.', label: 'activity.kind.wish' },
		{ value: 'release.', label: 'activity.kind.release' },
		{ value: 'download.', label: 'activity.kind.download' },
		{ value: 'import.', label: 'activity.kind.import' },
		{ value: 'library.', label: 'activity.kind.library' }
	] as const satisfies readonly { value: string; label: MessageKey }[];

	let kind = $state('');
	let events = $state<HistoryEvent[] | null>(null);
	let more = $state(false);
	let loadingMore = $state(false);
	let historyProblem = $state<string | null>(null);

	async function loadDownloads(): Promise<void> {
		try {
			downloads = await listDownloads({ includeRemoved });
			downloadProblem = null;
		} catch (cause) {
			downloadProblem = problemOf(cause).message ?? t('error.network');
		}
	}

	/** Everything that waits for a decision, then the latest imports. */
	async function loadImports(): Promise<void> {
		try {
			const [waiting, recent] = await Promise.all([
				listImports({ statuses: ['needs_attention'], limit: 50 }),
				listImports({ limit: 10 })
			]);
			const known = new Set(waiting.map((job) => job.id));
			imports = [...waiting, ...recent.filter((job) => !known.has(job.id))];
			importProblem = null;
		} catch (cause) {
			importProblem = problemOf(cause).message ?? t('error.network');
		}
	}

	async function loadBlocks(): Promise<void> {
		try {
			blocks = await listBlocks({ limit: 50 });
			blockProblem = null;
		} catch (cause) {
			blockProblem = problemOf(cause).message ?? t('error.network');
		}
	}

	async function loadHistory(): Promise<void> {
		try {
			const loaded = await listHistory({ eventType: kind || undefined, limit: PAGE });
			events = loaded;
			more = loaded.length === PAGE;
			historyProblem = null;
		} catch (cause) {
			historyProblem = problemOf(cause).message ?? t('error.network');
		}
	}

	async function loadMore(): Promise<void> {
		if (!events) return;
		loadingMore = true;
		try {
			const loaded = await listHistory({
				eventType: kind || undefined,
				limit: PAGE,
				offset: events.length
			});
			const known = new Set(events.map((event) => event.id));
			events.push(...loaded.filter((event) => !known.has(event.id)));
			more = loaded.length === PAGE;
		} catch (cause) {
			historyProblem = problemOf(cause).message ?? t('error.network');
		} finally {
			loadingMore = false;
		}
	}

	$effect(() => {
		void includeRemoved;
		void loadDownloads();
	});

	$effect(() => {
		void kind;
		events = null;
		void loadHistory();
	});

	void loadImports();
	void loadBlocks();

	function blocksChanged(): void {
		void loadBlocks();
		void loadHistory();
	}

	function importChanged(): void {
		void loadImports();
		void loadHistory();
	}

	// qBittorrent is asked once a minute; refreshing a bit more often keeps the page current.
	const running = $derived(
		(downloads?.some(isActive) ?? false) ||
			(imports?.some((job) => runningImportStatuses.includes(job.status)) ?? false)
	);
	$effect(() => {
		const timer = setInterval(
			() => {
				void loadDownloads();
				void loadImports();
				if ((events?.length ?? 0) <= PAGE) void loadHistory();
			},
			running ? 10_000 : 30_000
		);
		return () => clearInterval(timer);
	});

	// Every new history entry shows here at once (docs/oberflaeche.md#live-aktualisierung).
	$effect(() =>
		reloadOnLive(() => {
			void loadDownloads();
			void loadImports();
			void loadBlocks();
			if ((events?.length ?? 0) <= PAGE) void loadHistory();
		})
	);
</script>

<PageHeader title={t('activity.title')} />

<div class="grid max-w-4xl gap-8 uw:max-w-none uw:grid-cols-2 uw:items-start">
	<section class="grid gap-3" aria-labelledby="downloads-title">
		<div class="flex flex-wrap items-center justify-between gap-2">
			<h2 id="downloads-title" class="text-lg font-semibold">{t('activity.downloads')}</h2>
			<label class="flex items-center gap-2 text-sm text-fg-muted">
				<input type="checkbox" bind:checked={includeRemoved} class="size-4 accent-accent" />
				{t('activity.includeRemoved')}
			</label>
		</div>
		{#if downloadProblem}
			<p class="text-danger" role="alert">{downloadProblem}</p>
		{:else if downloads === null}
			<p class="text-fg-muted">{t('common.loading')}</p>
		{:else if downloads.length === 0}
			<p class="rounded-lg border border-dashed border-border px-4 py-8 text-center text-fg-muted">
				{t('activity.downloadsEmpty')}
			</p>
		{:else}
			<ul class="divide-y divide-border rounded-lg border border-border bg-surface-raised">
				{#each downloads as download (download.id)}
					<DownloadRow {download} />
				{/each}
			</ul>
		{/if}
	</section>

	<section class="grid gap-3" aria-labelledby="imports-title">
		<div class="flex flex-wrap items-start justify-between gap-2">
			<div class="grid gap-0.5">
				<h2 id="imports-title" class="text-lg font-semibold">{t('activity.imports')}</h2>
				<p class="text-sm text-fg-muted">{t('activity.importsHint')}</p>
			</div>
			<a
				href={resolve('/activity/existing')}
				class="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken"
			>
				<FolderSearch class="size-4" aria-hidden="true" />
				{t('existing.link')}
			</a>
		</div>
		{#if importProblem}
			<p class="text-danger" role="alert">{importProblem}</p>
		{:else if imports === null}
			<p class="text-fg-muted">{t('common.loading')}</p>
		{:else if imports.length === 0}
			<p class="rounded-lg border border-dashed border-border px-4 py-8 text-center text-fg-muted">
				{t('activity.importsEmpty')}
			</p>
		{:else}
			<ul class="divide-y divide-border rounded-lg border border-border bg-surface-raised">
				{#each imports as job (job.id)}
					<ImportCard {job} onchange={importChanged} />
				{/each}
			</ul>
		{/if}
	</section>

	<section class="grid gap-3" aria-labelledby="blocks-title">
		<div class="grid gap-0.5">
			<h2 id="blocks-title" class="text-lg font-semibold">{t('blocklist.title')}</h2>
			<p class="text-sm text-fg-muted">{t('blocklist.help')}</p>
		</div>
		{#if blockProblem}
			<p class="text-danger" role="alert">{blockProblem}</p>
		{:else if blocks === null}
			<p class="text-fg-muted">{t('common.loading')}</p>
		{:else if blocks.length === 0}
			<p class="rounded-lg border border-dashed border-border px-4 py-8 text-center text-fg-muted">
				{t('blocklist.empty')}
			</p>
		{:else}
			<BlockList {blocks} onchange={blocksChanged} />
		{/if}
	</section>

	<section class="grid gap-3" aria-labelledby="history-title">
		<div class="flex flex-wrap items-center justify-between gap-2">
			<h2 id="history-title" class="text-lg font-semibold">{t('activity.history')}</h2>
			<label class="flex items-center gap-2 text-sm text-fg-muted">
				{t('activity.kind')}
				<select
					bind:value={kind}
					class="rounded-md border border-border bg-surface px-2 py-1 text-sm text-fg"
				>
					{#each kinds as choice (choice.value)}
						<option value={choice.value}>{t(choice.label)}</option>
					{/each}
				</select>
			</label>
		</div>
		{#if historyProblem}
			<p class="text-danger" role="alert">{historyProblem}</p>
		{:else if events === null}
			<p class="text-fg-muted">{t('common.loading')}</p>
		{:else if events.length === 0}
			<p class="rounded-lg border border-dashed border-border px-4 py-8 text-center text-fg-muted">
				{t('activity.historyEmpty')}
			</p>
		{:else}
			<div class="rounded-lg border border-border bg-surface-raised">
				<HistoryList {events} />
			</div>
			{#if more}
				<button
					type="button"
					onclick={loadMore}
					disabled={loadingMore}
					class="justify-self-start rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken disabled:opacity-50"
				>
					{t('activity.more')}
				</button>
			{/if}
		{/if}
	</section>
</div>
