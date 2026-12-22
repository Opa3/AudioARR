<script lang="ts">
	import { page } from '$app/state';
	import { can } from '#lib/api/auth.ts';
	import { getSeriesPreview, type SeriesPreview } from '#lib/api/catalog.ts';
	import { requestSeries } from '#lib/api/discover.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import LanguageBadge from '#lib/components/LanguageBadge.svelte';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import BackLink from '#lib/discover/BackLink.svelte';
	import CoverTile from '#lib/discover/CoverTile.svelte';
	import { requestableVolume } from '#lib/discover/facts.ts';
	import { languageParam } from '#lib/discover/language.ts';
	import { authorHref } from '#lib/discover/links.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { portalState, wishAsks } from '#lib/portal/state.ts';
	import StateWord from '#lib/portal/StateWord.svelte';
	import FollowSeriesButton from '#lib/watchlist/FollowSeriesButton.svelte';
	import { reloadWatching, watching } from '#lib/watchlist/watching.svelte.ts';
	import { Check } from '@lucide/svelte';

	// A whole series (AP-171): every volume, what is there, and asking for the missing ones in
	// one go, minus what the user deselects (only with the permission `request_series`). Unless
	// unticked the request also follows the series, so later volumes come by themselves (AP-182).
	const asin = $derived(page.params.asin ?? '');
	const mayRequest = $derived(can(page.data.auth?.user, 'request_series'));
	const language = $derived(languageParam(page.url));

	let preview = $state<SeriesPreview | null>(null);
	let loadProblem = $state<string | null>(null);
	let selected = $state<Record<string, boolean>>({});
	let busy = $state(false);
	let problem = $state<string | null>(null);
	let follow = $state(true);

	async function load(): Promise<void> {
		const wanted = asin;
		loadProblem = null;
		try {
			const found = await getSeriesPreview(wanted, language);
			if (wanted !== asin) return;
			preview = found;
			selected = Object.fromEntries(
				found.volumes.filter(requestableVolume).map((hit) => [hit.asin, true])
			);
		} catch (cause) {
			loadProblem = problemOf(cause).message ?? t('error.network');
		}
	}

	$effect(() => {
		void asin;
		void language;
		preview = null;
		void load();
	});

	const requestable = $derived(preview?.volumes.filter(requestableVolume) ?? []);
	const chosen = $derived(requestable.filter((hit) => selected[hit.asin]).length);
	const owned = $derived(preview?.volumes.filter((hit) => hit.owned).length ?? 0);
	const authors = $derived([...new Set(preview?.volumes.flatMap((hit) => hit.authors) ?? [])]);
	/** The request can bring the following with it: allowed, and not following yet. */
	const mayFollow = $derived(watching.canFollow && watching.series[asin] === undefined);

	function selectAll(value: boolean): void {
		for (const hit of requestable) selected[hit.asin] = value;
	}

	async function submit(): Promise<void> {
		if (!preview) return;
		busy = true;
		problem = null;
		try {
			const skip = requestable.filter((hit) => !selected[hit.asin]).map((hit) => hit.asin);
			const withFollow = mayFollow && follow;
			await requestSeries(preview.asin, skip, withFollow);
			// The request is made: a list of followed series that did not load must not undo it.
			if (withFollow) await reloadWatching().catch(() => undefined);
			await load();
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}
</script>

<BackLink />

{#if loadProblem}
	<PageHeader title={t('series.title')} />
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
{:else if !preview}
	<PageHeader title={t('series.title')} />
	<p class="text-fg-muted">{t('common.loading')}</p>
{:else}
	<PageHeader title={preview.name}>
		{#snippet badge()}<LanguageBadge language={preview?.language} />{/snippet}
	</PageHeader>

	<div class="grid gap-6">
		<section
			class="grid gap-3 rounded-lg border border-border bg-surface-raised px-4 py-3"
			aria-label={t('series.title')}
		>
			<div class="flex flex-wrap items-center justify-between gap-3">
				<div class="grid gap-0.5 text-sm">
					{#if authors.length > 0}
						<p class="flex flex-wrap gap-x-2">
							{#each authors as author (author)}
								<a href={authorHref(author, preview.language)} class="font-medium link">{author}</a>
							{/each}
						</p>
					{/if}
					<p>
						{t('discover.series.summary', { volumes: preview.volumes.length, owned })}
						{#if owned > 0 && owned < preview.volumes.length}
							<span
								class="ml-1 inline-block rounded bg-accent-soft px-1.5 py-0.5 text-xs font-medium"
							>
								{t('discover.series.partly')}
							</span>
						{:else if owned > 0}
							<span class="ml-1 inline-flex items-center gap-1 text-xs font-medium text-ok">
								<Check class="size-3.5" aria-hidden="true" />
								{t('discover.series.complete')}
							</span>
						{/if}
					</p>
				</div>
				<div class="flex flex-wrap items-center gap-2">
					<FollowSeriesButton asin={preview.asin} />
					{#if preview.wish}
						{@const standing = portalState(
							{ status: preview.wish.status, asksYou: wishAsks(preview.wish) },
							i18n.locale
						)}
						<span class="inline-flex flex-wrap items-center gap-x-2 text-sm">
							{t('discover.series.requested')}
							{#if standing}<StateWord {standing} />{/if}
						</span>
					{:else if mayRequest && requestable.length > 0}
						<button
							type="button"
							onclick={submit}
							disabled={busy || chosen === 0}
							class="rounded-md bg-accent px-4 py-2 text-sm font-medium text-accent-fg disabled:opacity-50"
						>
							{t(
								chosen < requestable.length
									? 'discover.series.requestChosen'
									: 'discover.series.requestAll',
								{ count: chosen }
							)}
						</button>
					{/if}
				</div>
			</div>
			{#if mayRequest && !preview.wish && requestable.length > 0}
				<div class="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-fg-muted">
					<p>{t('discover.series.requestHelp')}</p>
					<button type="button" onclick={() => selectAll(true)} class="link">
						{t('discover.series.selectAll')}
					</button>
					<button type="button" onclick={() => selectAll(false)} class="link">
						{t('discover.series.selectNone')}
					</button>
				</div>
				{#if mayFollow}
					<label class="flex items-start gap-2 text-sm">
						<input type="checkbox" bind:checked={follow} class="mt-0.5 size-4 accent-accent" />
						<span class="grid gap-0.5">
							<span class="font-medium">{t('watchlist.followWith')}</span>
							<span class="text-fg-muted">{t('watchlist.followWithHelp')}</span>
						</span>
					</label>
				{/if}
			{:else if mayRequest && !preview.wish}
				<p class="text-sm text-fg-muted">{t('discover.series.nothingMissing')}</p>
			{/if}
			{#if problem}<p class="text-sm text-danger" role="alert">{problem}</p>{/if}
		</section>

		<div class="grid grid-cols-[repeat(auto-fill,minmax(9rem,1fr))] gap-x-3 gap-y-5">
			{#each preview.volumes as hit (hit.asin)}
				{@const own = hit.series.find((series) => series.asin === preview?.asin)}
				<div class="grid content-start gap-1">
					<!-- Single volumes are asked for on their own page; here the checkbox decides. -->
					<CoverTile {hit} wide position={own?.position ?? null} />
					{#if mayRequest && !preview.wish && requestableVolume(hit)}
						<label class="flex items-center gap-2 text-xs">
							<input
								type="checkbox"
								bind:checked={selected[hit.asin]}
								class="size-4 accent-accent"
								aria-label={t('discover.series.select', { title: hit.title })}
							/>
							<span aria-hidden="true">{t('discover.series.include')}</span>
						</label>
					{/if}
				</div>
			{/each}
		</div>
	</div>
{/if}
