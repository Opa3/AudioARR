<script lang="ts">
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import MetadataAssistant from '#lib/ai/MetadataAssistant.svelte';
	import { changePosition, getSeries, volumeBook, type SeriesDetail } from '#lib/api/library.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { createWish } from '#lib/api/wishes.ts';
	import LanguageBadge from '#lib/components/LanguageBadge.svelte';
	import LibraryLink from '#lib/components/LibraryLink.svelte';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { t } from '#lib/i18n/index.svelte.ts';
	import BookRow from '#lib/library/BookRow.svelte';
	import CountsBar from '#lib/library/CountsBar.svelte';
	import HardcoverPanel from '#lib/library/HardcoverPanel.svelte';
	import MonitorPanel from '#lib/library/MonitorPanel.svelte';
	import StatusBadge from '#lib/wishes/StatusBadge.svelte';
	import { wishStatusLabel, wishStatusTone } from '#lib/wishes/labels.ts';
	import { ArrowLeft } from '@lucide/svelte';

	const id = $derived(Number(page.params.id));

	let series = $state<SeriesDetail | null>(null);
	let loadProblem = $state<string | null>(null);
	let busy = $state(false);
	let problem = $state<string | null>(null);

	async function load(): Promise<void> {
		try {
			series = await getSeries(id);
			loadProblem = null;
		} catch (cause) {
			loadProblem = problemOf(cause).message ?? t('error.network');
		}
	}

	$effect(() => {
		void id;
		series = null;
		void load();
	});

	const books = $derived(series?.volumes.map(volumeBook) ?? []);
	const counts = $derived({
		books: books.length,
		owned: books.filter((book) => book.state === 'owned').length,
		wished: books.filter((book) => book.state === 'wished').length,
		missing: books.filter((book) => book.state === 'missing').length
	});

	async function unlock(bookId: number): Promise<void> {
		if (!series) return;
		problem = null;
		try {
			series = await changePosition(series.id, bookId, { locked: false });
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	async function wishSeries(): Promise<void> {
		if (!series) return;
		busy = true;
		problem = null;
		try {
			await createWish({ series_id: series.id });
			await load();
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}
</script>

<p class="mb-2">
	<a
		href={series
			? resolve('/library/authors/[id]', { id: String(series.author_id) })
			: resolve('/library')}
		class="inline-flex items-center gap-1 text-sm text-fg-muted hover:text-fg"
	>
		<ArrowLeft class="size-4" aria-hidden="true" />
		{t('library.author')}
	</a>
</p>

{#if loadProblem && !series}
	<PageHeader title={t('series.title')} />
	<p class="text-danger" role="alert">{loadProblem}</p>
{:else if !series}
	<PageHeader title={t('series.title')} />
	<p class="text-fg-muted">{t('common.loading')}</p>
{:else}
	<PageHeader title={series.name}>
		{#snippet badge()}<LanguageBadge language={series?.language} />{/snippet}
		{#snippet actions()}
			{#if series?.library_url}<LibraryLink href={series.library_url} />{/if}
		{/snippet}
	</PageHeader>
	<div class="grid max-w-4xl gap-4 uw:max-w-none">
		<section
			class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface-raised px-4 py-3"
		>
			<div class="min-w-48 flex-1 basis-64">
				<CountsBar {counts} />
			</div>
			{#if series.wish}
				<a
					href={resolve('/wishes/[id]', { id: String(series.wish.id) })}
					class="inline-flex items-center gap-2 text-sm hover:underline"
				>
					{t('series.wished')}
					<StatusBadge
						label={t(wishStatusLabel[series.wish.status])}
						tone={wishStatusTone[series.wish.status]}
					/>
				</a>
			{:else if counts.missing > 0}
				<button
					type="button"
					onclick={wishSeries}
					disabled={busy}
					class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50"
				>
					{t('library.wishMissing')}
				</button>
			{/if}
			{#if problem}<p class="w-full text-sm text-danger" role="alert">{problem}</p>{/if}
			<p class="w-full text-sm text-fg-muted">{t('series.help')}</p>
		</section>
		<MonitorPanel
			target="series"
			id={series.id}
			language={series.language}
			bind:monitoring={series.monitoring}
		/>
		<HardcoverPanel seriesId={series.id} onchange={load} />
		<MetadataAssistant seriesId={series.id} onapplied={load} />
		<ul class="uw-rows divide-y divide-border rounded-lg border border-border bg-surface-raised">
			{#each books as book, index (book.id)}
				<BookRow
					{book}
					position={series.volumes[index].position}
					positionLocked={series.volumes[index].position_locked}
					onunlock={() => unlock(book.id)}
					authorLinks={false}
				/>
			{/each}
		</ul>
	</div>
{/if}
