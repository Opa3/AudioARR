<script lang="ts">
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { can, isAdmin } from '#lib/api/auth.ts';
	import {
		listDownloads,
		listHistory,
		type Download,
		type HistoryEvent
	} from '#lib/api/activity.ts';
	import { listBlocks, type Block } from '#lib/api/blocklist.ts';
	import { listImports, runningImportStatuses, type ImportJob } from '#lib/api/imports.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { listQuestions, type Question } from '#lib/api/questions.ts';
	import { getWish, isOpen, wishTitle, type Wish } from '#lib/api/wishes.ts';
	import BlockList from '#lib/activity/BlockList.svelte';
	import DownloadRow from '#lib/activity/DownloadRow.svelte';
	import HistoryList from '#lib/activity/HistoryList.svelte';
	import LanguageBadge from '#lib/components/LanguageBadge.svelte';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import ImportCard from '#lib/imports/ImportCard.svelte';
	import ImportDecision from '#lib/imports/ImportDecision.svelte';
	import ManualImportForm from '#lib/imports/ManualImportForm.svelte';
	import M4bSection from '#lib/m4b/M4bSection.svelte';
	import { formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import Cover from '#lib/wishes/Cover.svelte';
	import FallbackNote from '#lib/wishes/FallbackNote.svelte';
	import NotifyMe from '#lib/wishes/NotifyMe.svelte';
	import QuestionPanel from '#lib/wishes/QuestionPanel.svelte';
	import ReportProblem from '#lib/reports/ReportProblem.svelte';
	import RequestProgress from '#lib/wishes/RequestProgress.svelte';
	import { barFraction } from '#lib/wishes/progress.ts';
	import ReleaseList from '#lib/wishes/ReleaseList.svelte';
	import ReleaseAdvice from '#lib/ai/ReleaseAdvice.svelte';
	import type { ReleaseAdvice as Advice } from '#lib/api/ai.ts';
	import StatusBadge from '#lib/wishes/StatusBadge.svelte';
	import WishActions from '#lib/wishes/WishActions.svelte';
	import WishChange from '#lib/wishes/WishChange.svelte';
	import WishOptions from '#lib/wishes/WishOptions.svelte';
	import WishRow from '#lib/wishes/WishRow.svelte';
	import { busyStatuses, wishStatusLabel, wishStatusTone } from '#lib/wishes/labels.ts';
	import { reloadOnLive } from '#lib/live.ts';
	import { ArrowLeft } from '@lucide/svelte';

	const id = $derived(Number(page.params.id));
	const autoSearch = $derived(page.url.searchParams.get('search') === '1');

	/** The search was started: without the parameter "Jetzt suchen" works a second time. */
	function forgetSearch(): void {
		void goto(resolve('/wishes/[id]', { id: String(id) }), {
			replace: true,
			reset: false
		});
	}
	// Portal users see the wish and its volumes; releases, downloads, imports and the history
	// are for admins (the API refuses them anyway).
	const admin = $derived(isAdmin(page.data.auth?.user));
	const seesRequester = $derived(
		can(page.data.auth?.user, 'view_requests') || can(page.data.auth?.user, 'manage_requests')
	);

	let wish = $state<Wish | null>(null);
	let downloads = $state<Download[]>([]);
	let events = $state<HistoryEvent[]>([]);
	let imports = $state<ImportJob[]>([]);
	let blocks = $state<Block[]>([]);
	/** Counts changes of the blocklist, so the hits load their rejections again. */
	let blockVersion = $state(0);
	let loadProblem = $state<string | null>(null);
	/** Second opinion of the AI on the hits, if one was asked for. */
	let advice = $state<Advice | null>(null);
	/** Questions about the wish and its volumes, newest first, for those who see who asked. */
	let questions = $state<Question[]>([]);

	async function loadQuestions(): Promise<void> {
		if (!seesRequester) return;
		try {
			questions = await listQuestions({ wish_id: id, state: 'all' });
		} catch {
			// The page shows the wish without them; the list of wishes still names its question.
		}
	}

	async function load(): Promise<void> {
		void loadQuestions();
		if (!admin) {
			try {
				wish = await getWish(id);
				loadProblem = null;
			} catch (cause) {
				loadProblem = problemOf(cause).message ?? t('error.network');
			}
			return;
		}
		try {
			const [loaded, loadedDownloads, loadedEvents, loadedImports, loadedBlocks] =
				await Promise.all([
					getWish(id),
					listDownloads({ wishId: id, includeRemoved: true }),
					listHistory({ wishId: id, limit: 50 }),
					listImports({ wishId: id, limit: 20 }),
					listBlocks({ wishId: id })
				]);
			wish = loaded;
			downloads = loadedDownloads;
			events = loadedEvents;
			imports = loadedImports;
			blocks = loadedBlocks;
			loadProblem = null;
		} catch (cause) {
			loadProblem = problemOf(cause).message ?? t('error.network');
		}
	}

	$effect(() => {
		void id;
		wish = null;
		questions = [];
		void load();
	});

	const working = $derived(
		wish !== null &&
			(busyStatuses.includes(wish.status) ||
				wish.volumes.some((volume) => busyStatuses.includes(volume.status)) ||
				imports.some((job) => runningImportStatuses.includes(job.status)))
	);
	$effect(() => {
		if (!working) return;
		const timer = setInterval(load, 10_000);
		return () => clearInterval(timer);
	});

	// Events of this wish or of one of its volumes reload the page at once.
	$effect(() =>
		reloadOnLive(load, {
			filter: (event) =>
				event.wish_id !== null &&
				(event.wish_id === id ||
					(wish?.volumes.some((volume) => volume.id === event.wish_id) ?? false))
		})
	);

	const book = $derived(wish?.book ?? null);
	const primarySeries = $derived(book?.series.find((series) => series.is_primary) ?? null);
	// Searching or picking makes no sense while a download or import runs, nor before the
	// approval of a portal user's wish.
	const canGrab = $derived(
		wish !== null &&
			isOpen(wish.status) &&
			!['awaiting_approval', 'downloading', 'importing', 'converting'].includes(wish.status)
	);
	const canSearch = $derived(canGrab);
	// A book wish can be imported by hand while it is open and no import runs.
	const canImport = $derived(
		wish !== null &&
			wish.series === null &&
			isOpen(wish.status) &&
			!['awaiting_approval', 'importing', 'converting'].includes(wish.status)
	);

	// A single book wish that needs a person: the decision sits right under the wish, with the
	// import that waits (if there is one) and the ways out. The other imports stay in their list.
	const decide = $derived(
		admin &&
			wish !== null &&
			wish.series === null &&
			wish.status === 'needs_attention' &&
			!imports.some((job) => runningImportStatuses.includes(job.status))
	);
	const waiting = $derived(imports.filter((job) => job.status === 'needs_attention'));
	const otherImports = $derived(imports.filter((job) => job.status !== 'needs_attention'));
	/** The wish's download that runs or lies finished in the download folder. */
	const current = $derived(
		downloads.find(
			(download) =>
				download.removed_at === null &&
				[
					'pending',
					'queued',
					'downloading',
					'stalled',
					'paused',
					'checking',
					'seeding',
					'completed'
				].includes(download.stage)
		) ?? null
	);

	function changed(updated: Wish): void {
		if (wish && updated.id === wish.id) wish = updated;
		else if (wish) {
			const index = wish.volumes.findIndex((volume) => volume.id === updated.id);
			if (index >= 0) wish.volumes[index] = updated;
		}
		void load();
	}

	function blocksChanged(): void {
		blockVersion++;
		void load();
	}

	const blockedIds = $derived(
		blocks.map((block) => block.release_id).filter((id): id is number => id !== null)
	);
</script>

<p class="mb-2">
	<a
		href={resolve('/wishes')}
		class="inline-flex items-center gap-1 text-sm text-fg-muted hover:text-fg"
	>
		<ArrowLeft class="size-4" aria-hidden="true" />
		{t('wishes.title')}
	</a>
</p>

{#if loadProblem && !wish}
	<PageHeader title={t('wish.title')} />
	<div class="grid justify-items-start gap-3" role="alert">
		<p class="text-danger">{loadProblem}</p>
		<button
			type="button"
			onclick={load}
			class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg"
		>
			{t('common.retry')}
		</button>
	</div>
{:else if !wish}
	<PageHeader title={t('wish.title')} />
	<p class="text-fg-muted">{t('common.loading')}</p>
{:else}
	<PageHeader
		title={wish.series ? t('wish.seriesTitle', { name: wishTitle(wish) }) : wishTitle(wish)}
	/>

	<div class="grid max-w-4xl gap-6 uw:max-w-none" data-page="detail">
		<section class="flex gap-4 rounded-lg border border-border bg-surface-raised px-4 py-4">
			<Cover
				url={book?.cover_url ?? null}
				size="lg"
				progress={wish.progress ? barFraction(wish.progress) : null}
			/>
			<div class="grid min-w-0 flex-1 content-start gap-1.5">
				{#if book?.subtitle}<p class="text-fg-muted">{book.subtitle}</p>{/if}
				{#if book && book.authors.length > 0}
					<p>{book.authors.map((author) => author.name).join(', ')}</p>
				{/if}
				{#if primarySeries}
					<p class="text-sm">
						{primarySeries.position
							? t('edition.seriesVolume', {
									series: primarySeries.name,
									position: primarySeries.position
								})
							: primarySeries.name}
					</p>
				{/if}
				<p class="flex flex-wrap items-center gap-2 text-sm text-fg-muted">
					<LanguageBadge language={wish.language} />
					{t(`settings.language.${wish.language}`)}
					{#if wish.edition_id !== null}· {t('wish.pinned')}{/if}
				</p>
				<WishOptions {wish} />
				{#if wish.replaces}
					<p class="text-sm">
						{t('upgrade.replaces', { path: wish.replaces.path, quality: wish.replaces.quality })}
					</p>
				{/if}
				{#if wish.progress}
					<div class="pt-1"><RequestProgress progress={wish.progress} badge={!admin} /></div>
				{/if}
				{#if admin || !wish.progress || wish.status_message}
					<div class="flex flex-wrap items-center gap-2 pt-1">
						{#if admin || !wish.progress}
							<StatusBadge
								label={t(wishStatusLabel[wish.status])}
								tone={wishStatusTone[wish.status]}
							/>
						{/if}
						{#if wish.status_message}<span class="text-sm">{wish.status_message}</span>{/if}
					</div>
				{/if}
				<FallbackNote {wish} />
				<p class="text-xs text-fg-muted">
					{t('wish.created', { when: formatRelative(wish.created_at, i18n.locale) })}
					{#if seesRequester && wish.requested_by}
						· {t('wish.requestedBy', { name: wish.requested_by })}
					{/if}
					{#if wish.last_searched_at}
						· {t('wish.lastSearched', {
							when: formatRelative(wish.last_searched_at, i18n.locale)
						})}
					{/if}
				</p>
				<div class="pt-1">
					<WishActions {wish} onchange={changed} hidden={['decide']} />
				</div>
				{#if wish.parent_id === null && typeof wish.notify_me === 'boolean'}
					<NotifyMe {wish} onchange={changed} />
				{/if}
				{#if book !== null && wish.series === null && wish.status === 'fulfilled'}
					<div class="pt-1">
						{#key book.id}<ReportProblem bookId={book.id} wishId={wish.id} {admin} />{/key}
					</div>
				{/if}
			</div>
		</section>

		{#if questions.length > 0}
			<QuestionPanel wishId={wish.id} {questions} onchange={load} />
		{/if}

		{#if wish.actions.includes('approve')}
			<WishChange {wish} onchange={changed} />
		{/if}

		{#if decide}
			{#if waiting.length > 0}
				{#each waiting as job (job.id)}
					<ImportDecision {wish} {job} onchange={() => load()} />
				{/each}
			{:else}
				<ImportDecision {wish} onchange={() => load()} />
			{/if}
		{/if}

		{#if wish.series}
			<section class="grid gap-2" aria-labelledby="volumes-title">
				<h2 id="volumes-title" class="text-lg font-semibold">{t('wish.volumesTitle')}</h2>
				{#if wish.volumes.length === 0}
					<p class="text-fg-muted">{t('wish.noVolumes')}</p>
				{:else}
					<ul class="divide-y divide-border rounded-lg border border-border bg-surface-raised">
						{#each wish.volumes as volume (volume.id)}
							<WishRow wish={volume} onchange={changed} />
						{/each}
					</ul>
				{/if}
			</section>
		{:else if admin}
			{#key wish.id}
				{#if canGrab && wish.series === null}
					<ReleaseAdvice wishId={wish.id} onadvice={(value) => (advice = value)} />
				{/if}
				<ReleaseList
					wishId={wish.id}
					language={wish.language}
					{canSearch}
					{canGrab}
					{autoSearch}
					onautosearch={forgetSearch}
					{blockedIds}
					{blockVersion}
					{advice}
					{current}
					ongrab={() => load()}
					onblock={blocksChanged}
				/>
			{/key}
		{/if}

		{#if admin && wish.series === null && (otherImports.length > 0 || (canImport && !decide))}
			<section id="imports" class="grid scroll-mt-4 gap-2" aria-labelledby="imports-title">
				<h2 id="imports-title" class="text-lg font-semibold">{t('import.title')}</h2>
				{#if otherImports.length > 0}
					<ul class="divide-y divide-border rounded-lg border border-border bg-surface-raised">
						{#each otherImports as job (job.id)}
							<ImportCard {job} showWish={false} onchange={() => load()} />
						{/each}
					</ul>
				{/if}
				{#if canImport && !decide}
					{#key wish.id}
						<ManualImportForm
							wishId={wish.id}
							initialPath={imports[0]?.source_path ?? ''}
							open={page.url.hash === '#imports'}
							onimport={() => load()}
						/>
					{/key}
				{/if}
			</section>
		{/if}

		{#if admin && wish.series === null && book !== null}
			{#key book.id}
				<M4bSection bookId={book.id} inLibrary={wish.status === 'fulfilled'} />
			{/key}
		{/if}

		{#if blocks.length > 0}
			<section class="grid gap-2" aria-labelledby="blocks-title">
				<h2 id="blocks-title" class="text-lg font-semibold">{t('blocklist.title')}</h2>
				<BlockList {blocks} showBook={false} onchange={blocksChanged} />
			</section>
		{/if}

		{#if downloads.length > 0}
			<section class="grid gap-2" aria-labelledby="downloads-title">
				<h2 id="downloads-title" class="text-lg font-semibold">{t('activity.downloads')}</h2>
				<ul class="divide-y divide-border rounded-lg border border-border bg-surface-raised">
					{#each downloads as download (download.id)}
						<DownloadRow {download} showBook={wish.series !== null} />
					{/each}
				</ul>
			</section>
		{/if}

		{#if admin}
			<section class="grid gap-2" aria-labelledby="history-title">
				<h2 id="history-title" class="text-lg font-semibold">{t('activity.history')}</h2>
				{#if events.length === 0}
					<p class="text-fg-muted">{t('activity.historyEmpty')}</p>
				{:else}
					<div class="rounded-lg border border-border bg-surface-raised">
						<HistoryList {events} wishLinks={wish.series !== null} />
					</div>
				{/if}
			</section>
		{/if}
	</div>
{/if}
