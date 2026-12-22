<script lang="ts">
	import {
		getImportReview,
		runImport,
		type ImportJob,
		type ImportProblem,
		type ImportReview
	} from '#lib/api/imports.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import type { Wish } from '#lib/api/wishes.ts';
	import { formatBytes } from '#lib/format.ts';
	import { hasMessage, i18n, t } from '#lib/i18n/index.svelte.ts';
	import StatusBadge from '#lib/wishes/StatusBadge.svelte';
	import { downloadStageLabel, downloadStageTone } from '#lib/wishes/labels.ts';
	import ManualImportForm from './ManualImportForm.svelte';
	import { comparison, confirmableCodes, seededText } from './decision.ts';
	import { detailText, problemText } from './labels';

	let {
		wish,
		job = null,
		onchange
	}: {
		wish: Wish;
		/** The import that waits for a decision. Without one the wish needs a person all the same
		 * (a download in error, a pack that was not recognized): then only the choices are shown. */
		job?: ImportJob | null;
		/** The page loads again: something was decided. */
		onchange: () => void;
	} = $props();

	let review = $state<ImportReview | null>(null);
	let busy = $state(false);
	let problem = $state<string | null>(null);
	let folderOpen = $state(false);

	$effect(() => {
		review = null;
		if (job === null) return;
		const id = job.id;
		void getImportReview(id).then(
			(loaded) => {
				if (job?.id === id) review = loaded;
			},
			() => {
				// The decision works without the comparison: the problems come with the import.
			}
		);
	});

	const problems = $derived(job?.problems ?? []);
	const confirmable = $derived(job ? confirmableCodes(job) : []);
	const blocking = $derived(problems.filter((entry) => !entry.overridable));
	const rows = $derived(review ? comparison(review, problems) : []);
	const download = $derived(review?.download ?? null);
	const release = $derived(download?.release ?? null);
	const replaces = $derived(review?.replaceable ?? false);
	const seeded = $derived(download ? seededText(download) : null);

	function codeText(entry: ImportProblem): string {
		const key = `import.problem.${entry.code}`;
		return hasMessage(key) ? t(key) : entry.text;
	}

	async function run(accept: string[]): Promise<void> {
		busy = true;
		problem = null;
		try {
			await runImport(job?.id ?? 0, accept);
			onchange();
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	function toReleases(): void {
		document.getElementById('releases')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
	}

	const option = 'grid gap-1.5 sm:grid-cols-[15rem_1fr] sm:items-start sm:gap-x-4';
	const choice =
		'inline-flex min-h-9 items-center justify-center rounded-md border border-border-strong px-3.5 py-1.5 text-sm font-bold hover:bg-surface-hover disabled:opacity-50';
	const primary =
		'inline-flex min-h-9 items-center justify-center rounded-md bg-accent px-3.5 py-1.5 text-sm font-bold text-accent-fg disabled:opacity-50';
</script>

<section
	id="decision"
	class="grid scroll-mt-4 gap-5 rounded-lg border border-danger bg-surface-raised px-4 py-4"
	aria-labelledby="decision-title"
>
	<header class="grid gap-1">
		<h2 id="decision-title" class="text-lg font-semibold">{t('decision.title')}</h2>
		<p class="text-sm text-fg-muted">{job ? t('decision.lead') : t('decision.leadOpen')}</p>
	</header>

	{#if job && (problems.length > 0 || job.error)}
		<div class="grid gap-1.5">
			<h3 class="text-sm font-medium">{t('decision.why')}</h3>
			<ul class="grid gap-1.5">
				{#each problems as entry, index (index)}
					{@const detail = detailText(entry)}
					<li class="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 text-sm">
						<StatusBadge
							label={t(entry.overridable ? 'decision.canConfirm' : 'decision.mustFix')}
							tone={entry.overridable ? 'warn' : 'danger'}
						/>
						<span class="font-medium">{codeText(entry)}</span>
						{#if detail}<span class="break-all text-fg-muted">{detail}</span>{/if}
					</li>
				{/each}
				{#if job.error}
					<li class="text-sm break-words">{job.error}</li>
				{/if}
			</ul>
			{#each job.warnings as entry, index (index)}
				<p class="text-xs text-fg-muted">{problemText(entry)}</p>
			{/each}
		</div>
	{:else if !job && wish.status_message}
		<p class="text-sm">{wish.status_message}</p>
	{/if}

	{#if job && review && (rows.length > 0 || download)}
		<div class="grid gap-2">
			<h3 class="text-sm font-medium">{t('decision.compare')}</h3>
			{#if rows.length > 0}
				<dl
					class="grid grid-cols-[auto_1fr_1fr] gap-x-4 gap-y-1.5 rounded-md border border-border bg-surface px-3 py-2.5 text-sm"
				>
					<dt></dt>
					<dd class="text-xs font-medium text-fg-muted uppercase">{t('decision.catalog')}</dd>
					<dd class="text-xs font-medium text-fg-muted uppercase">{t('decision.download')}</dd>
					{#each rows as row (row.key)}
						<dt class="text-fg-muted">{t(row.label)}</dt>
						<dd class="break-words">{row.catalog ?? '–'}</dd>
						<dd
							class={[
								'break-words',
								row.tone === 'danger' && 'font-medium text-danger',
								row.tone === 'warn' && 'font-medium text-warn'
							]}
						>
							{row.found ?? '–'}
							{#if row.note}<span class="block text-xs font-normal">{row.note}</span>{/if}
						</dd>
					{/each}
				</dl>
			{/if}
			{#if download}
				<div class="grid gap-1 rounded-md border border-border bg-surface px-3 py-2.5 text-sm">
					<p class="text-xs font-medium text-fg-muted uppercase">{t('decision.release')}</p>
					<p class="font-medium break-words">{release?.title ?? download.name}</p>
					<div class="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-fg-muted">
						<StatusBadge
							label={t(downloadStageLabel[download.stage])}
							tone={downloadStageTone[download.stage]}
						/>
						{#if release}<span>{release.indexer_name}</span>{/if}
						{#if (download.size_bytes ?? release?.size_bytes) != null}
							<span
								>{formatBytes(download.size_bytes ?? release?.size_bytes ?? 0, i18n.locale)}</span
							>
						{/if}
						{#if release?.seeders != null}
							<span>{t('release.peers', { seeders: release.seeders, leechers: 0 })}</span>
						{/if}
						{#if seeded}<span>{seeded}</span>{/if}
					</div>
				</div>
			{/if}
		</div>
	{:else if job && review && !download}
		<p class="text-sm text-fg-muted">{t('decision.noDownload')}</p>
	{/if}

	{#if job}
		<div class="grid gap-0.5 text-xs break-all text-fg-muted">
			<p>{t('import.source', { path: job.source_path })}</p>
			{#if job.target}<p>{t('import.target', { path: job.target })}</p>{/if}
		</div>
	{/if}

	<div class="grid gap-3.5 border-t border-border pt-4">
		<h3 class="text-sm font-medium">{t('decision.options')}</h3>

		{#if job}
			<div class={option}>
				{#if blocking.length > 0}
					<button type="button" onclick={() => run([])} disabled={busy} class={choice}>
						{t('decision.retry')}
					</button>
					<p class="text-sm text-fg-muted">
						{t('decision.acceptBlocked')}
						{t('decision.retryHint')}
					</p>
				{:else if confirmable.length > 0}
					<button type="button" onclick={() => run(confirmable)} disabled={busy} class={primary}>
						{t('decision.accept')}
					</button>
					<p class="text-sm text-fg-muted">{t('decision.acceptHint')}</p>
				{:else}
					<button type="button" onclick={() => run([])} disabled={busy} class={primary}>
						{t('decision.retry')}
					</button>
					<p class="text-sm text-fg-muted">{t('decision.retryHint')}</p>
				{/if}
			</div>
		{/if}

		<div class={option}>
			<button type="button" onclick={toReleases} class={choice}>
				{t('decision.otherRelease')}
			</button>
			<p class="text-sm text-fg-muted">
				{replaces ? t('decision.otherReleaseReplaces') : t('decision.otherReleaseHint')}
			</p>
		</div>

		<div class={option}>
			<button
				type="button"
				onclick={() => (folderOpen = !folderOpen)}
				aria-expanded={folderOpen}
				class={choice}
			>
				{t('decision.otherFolder')}
			</button>
			<p class="text-sm text-fg-muted">{t('decision.otherFolderHint')}</p>
		</div>
		{#if folderOpen}
			<div class="rounded-md border border-border bg-surface px-3 py-3">
				<ManualImportForm
					wishId={wish.id}
					initialPath={job?.source_path ?? ''}
					bare
					onimport={() => onchange()}
				/>
			</div>
		{/if}

		{#if problem}
			<p class="text-sm text-danger" role="alert">{problem}</p>
		{/if}
	</div>
</section>
