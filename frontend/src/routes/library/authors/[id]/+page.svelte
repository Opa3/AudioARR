<script lang="ts">
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { getAuthor, type AuthorDetail, type SeriesSummary } from '#lib/api/library.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { createWish } from '#lib/api/wishes.ts';
	import LanguageBadge from '#lib/components/LanguageBadge.svelte';
	import LibraryLink from '#lib/components/LibraryLink.svelte';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { t } from '#lib/i18n/index.svelte.ts';
	import BookRow from '#lib/library/BookRow.svelte';
	import CountsBar from '#lib/library/CountsBar.svelte';
	import MonitorPanel from '#lib/library/MonitorPanel.svelte';
	import StatusBadge from '#lib/wishes/StatusBadge.svelte';
	import { wishStatusLabel, wishStatusTone } from '#lib/wishes/labels.ts';
	import { ArrowLeft } from '@lucide/svelte';

	const id = $derived(Number(page.params.id));

	let author = $state<AuthorDetail | null>(null);
	let loadProblem = $state<string | null>(null);
	let busy = $state<number | null>(null);
	let problems = $state<Record<number, string>>({});

	async function load(): Promise<void> {
		try {
			author = await getAuthor(id);
			loadProblem = null;
		} catch (cause) {
			loadProblem = problemOf(cause).message ?? t('error.network');
		}
	}

	$effect(() => {
		void id;
		author = null;
		void load();
	});

	async function wishGaps(series: SeriesSummary): Promise<void> {
		busy = series.id;
		delete problems[series.id];
		try {
			await createWish({ series_id: series.id });
			await load();
		} catch (cause) {
			problems[series.id] = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = null;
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

{#if loadProblem && !author}
	<PageHeader title={t('library.author')} />
	<p class="text-danger" role="alert">{loadProblem}</p>
{:else if !author}
	<PageHeader title={t('library.author')} />
	<p class="text-fg-muted">{t('common.loading')}</p>
{:else}
	<PageHeader title={author.name}>
		{#snippet actions()}
			{#if author?.library_url}<LibraryLink href={author.library_url} />{/if}
		{/snippet}
	</PageHeader>
	<div class="grid max-w-4xl gap-6 uw:max-w-none">
		<div class="max-w-md"><CountsBar counts={author} /></div>
		<MonitorPanel target="authors" id={author.id} bind:monitoring={author.monitoring} />

		{#if author.series_list.length > 0}
			<section class="grid gap-2" aria-labelledby="series-title">
				<h2 id="series-title" class="text-lg font-semibold">{t('library.series')}</h2>
				<ul
					class="uw-rows divide-y divide-border rounded-lg border border-border bg-surface-raised"
				>
					{#each author.series_list as series (series.id)}
						<li class="grid gap-2 px-4 py-3 sm:grid-cols-[1fr_16rem] sm:gap-6">
							<div class="grid content-start gap-1">
								<p class="flex flex-wrap items-center gap-2">
									<LanguageBadge language={series.language} />
									<a
										href={resolve('/library/series/[id]', { id: String(series.id) })}
										class="font-medium hover:underline"
									>
										{series.name}
									</a>
								</p>
								<p class="text-sm text-fg-muted">
									{t(`settings.language.${series.language}`)}
									{#if series.gaps > 0}· {t('library.gaps', { count: series.gaps })}{/if}
								</p>
								<div class="flex flex-wrap items-center gap-2">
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
									{:else if series.gaps > 0}
										<button
											type="button"
											onclick={() => wishGaps(series)}
											disabled={busy !== null}
											class="rounded-md border border-border px-2 py-1 text-xs hover:bg-surface-sunken disabled:opacity-50"
										>
											{t('library.wishGaps', { count: series.gaps })}
										</button>
									{/if}
								</div>
								{#if problems[series.id]}
									<p class="text-sm text-danger" role="alert">{problems[series.id]}</p>
								{/if}
							</div>
							<CountsBar counts={series} />
						</li>
					{/each}
				</ul>
			</section>
		{/if}

		{#if author.standalone.length > 0}
			<section class="grid gap-2" aria-labelledby="standalone-title">
				<h2 id="standalone-title" class="text-lg font-semibold">{t('library.standalone')}</h2>
				<ul
					class="uw-rows divide-y divide-border rounded-lg border border-border bg-surface-raised"
				>
					{#each author.standalone as book (book.id)}
						<BookRow {book} authorLinks={false} />
					{/each}
				</ul>
			</section>
		{/if}
	</div>
{/if}
