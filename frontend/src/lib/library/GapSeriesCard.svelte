<script lang="ts">
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { can } from '#lib/api/auth.ts';
	import type { GapSeries, GapVolume } from '#lib/api/gaps.ts';
	import { knownWishes, sameWish, wishOf } from '#lib/book/known.svelte.ts';
	import LanguageBadge from '#lib/components/LanguageBadge.svelte';
	import { authorHref, bookHref, seriesHref } from '#lib/discover/links.ts';
	import { formatDate, isUndated } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { portalState, wishAsks } from '#lib/portal/state.ts';
	import StateWord from '#lib/portal/StateWord.svelte';
	import Cover from '#lib/wishes/Cover.svelte';
	import { barFraction, stageLabel, stageTone } from '#lib/wishes/progress.ts';
	import StatusBadge from '#lib/wishes/StatusBadge.svelte';
	import WishRefBadge from '#lib/wishes/WishRefBadge.svelte';
	import { holeVolumes, laterVolumes, openVolumes, positionRanges, skipForHoles } from './gaps';

	/**
	 * One series of the library that is not complete (docs/bibliothek.md): how much of it is
	 * there, every volume as a place in a strip, and below it what is missing or on its way.
	 * The same card serves the request app and the admin area; only links and wording differ. The
	 * request app says how far a request is in its words (`lib/portal/state.ts`), the admin area
	 * keeps its badges. A single volume is asked for at once only in the admin area; in the
	 * request app its title opens the book, where it is asked for (portal "Buch als Bühne"), and
	 * its word follows what this tab learnt there (`wishOf`).
	 */
	let {
		series,
		area,
		busy,
		problems,
		onseries,
		onvolume
	}: {
		series: GapSeries;
		/** `app`: links lead to the pages of the request app. `admin`: to the library pages. */
		area: 'app' | 'admin';
		/** The key of the request that runs right now, of any card. */
		busy: string | null;
		/** Why a request failed, by its key. */
		problems: Record<string, string>;
		/** Ask for the missing volumes; `skip` leaves volumes out by their ASIN. */
		onseries: (series: GapSeries, key: string, skip: string[]) => void;
		/** Ask for one volume (the admin area only). */
		onvolume: (series: GapSeries, volume: GapVolume, key: string) => void;
	} = $props();

	/** Cards list this many volumes; the rest opens on demand. */
	const SHOWN = 4;
	/** Up to this many volumes each gets its own place in the strip; beyond, a bar. */
	const STRIP = 40;

	const user = $derived(page.data.auth?.user);
	const maySeries = $derived(can(user, 'request_series'));
	const mayVolume = $derived(can(user, 'request'));

	const counted = $derived(series.volumes.filter((volume) => volume.counted));
	const open = $derived(openVolumes(series));
	const holes = $derived(holeVolumes(series));
	const later = $derived(laterVolumes(series));
	const onlyHoles = $derived(holes.length > 0 && later.length > 0 ? skipForHoles(series) : null);
	let all = $state(false);
	const listed = $derived(all ? open : open.slice(0, SHOWN));

	const wishedLabel = $derived(area === 'admin' ? 'gaps.state.wished' : 'gaps.state.requested');
	const seriesKey = $derived(`series:${series.series_id}`);
	const holesKey = $derived(`holes:${series.series_id}`);
	const volumeKey = (volume: GapVolume): string => `book:${volume.book_id}`;

	const seriesLink = $derived(
		area === 'admin'
			? resolve('/library/series/[id]', { id: String(series.series_id) })
			: series.asin
				? seriesHref(series.asin, series.language)
				: null
	);

	function numbered(volume: GapVolume): string {
		return volume.position
			? t('gaps.volumeNumber', { position: volume.position })
			: t('gaps.noNumber');
	}

	function stateLabel(volume: GapVolume): string {
		if (volume.state === 'owned') {
			return t(volume.owned_as === 'omnibus' ? 'gaps.state.inOmnibus' : 'gaps.state.owned');
		}
		if (volume.state === 'wished') return t(wishedLabel);
		if (volume.announced) return t('gaps.state.announced');
		return t(volume.hole ? 'gaps.state.hole' : 'gaps.state.later');
	}

	const place =
		'grid h-7 min-w-7 place-items-center rounded-[5px] px-1.5 text-xs font-bold tabular-nums';

	function placeClass(volume: GapVolume): string {
		if (volume.state === 'owned') return 'bg-surface-hover text-fg-muted';
		if (volume.state === 'wished') return 'border border-info text-info';
		if (volume.hole) return 'border border-dashed border-fg text-fg';
		return 'border border-dashed border-border-strong text-fg-faint';
	}

	const percent = (count: number): string =>
		`${series.total > 0 ? (count / series.total) * 100 : 0}%`;

	const wide =
		'rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50';
	const quiet =
		'rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken disabled:opacity-50';
	const small =
		'rounded-md border border-border px-2.5 py-1 text-xs font-semibold hover:bg-surface-sunken disabled:opacity-50';
</script>

<li class="grid gap-3.5 px-4 py-4 sm:px-5">
	<div class="flex flex-wrap items-start justify-between gap-x-4 gap-y-3">
		<div class="grid min-w-0 gap-1">
			<h3
				class={[
					area === 'admin'
						? 'font-title text-[1.1875rem] leading-snug font-medium'
						: 'text-base leading-snug font-semibold'
				]}
			>
				{#if seriesLink}
					<a href={seriesLink} class="hover:underline">{series.name}</a>
				{:else}
					{series.name}
				{/if}
			</h3>
			<p class="flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-sm text-fg-muted">
				<LanguageBadge language={series.language} />
				{#if area === 'app'}
					<a href={authorHref(series.author, series.language)} class="hover:underline">
						{series.author}
					</a>
				{:else}
					<span>{series.author}</span>
				{/if}
				<span aria-hidden="true">·</span>
				<span>{t('gaps.owned', { owned: series.owned, total: series.total })}</span>
			</p>
		</div>

		<div class="flex flex-wrap items-center gap-2">
			{#if series.wish && area === 'app'}
				{@const standing = portalState(
					{ status: series.wish.status, asksYou: wishAsks(series.wish) },
					i18n.locale
				)}
				<span class="inline-flex flex-wrap items-center gap-x-2 text-sm text-fg-muted">
					{t('discover.series.requested')}
					{#if standing}<StateWord {standing} class="text-fg" />{/if}
				</span>
			{:else if series.wish}
				<WishRefBadge wish={series.wish}>{t('gaps.seriesWished')}</WishRefBadge>
			{:else if maySeries && series.missing > 0}
				{#if onlyHoles}
					<button
						type="button"
						onclick={() => onseries(series, holesKey, onlyHoles)}
						disabled={busy !== null}
						class={quiet}
					>
						{t('gaps.onlyHoles', { count: holes.length })}
					</button>
				{/if}
				<button
					type="button"
					onclick={() => onseries(series, seriesKey, series.skip_asins)}
					disabled={busy !== null}
					class={wide}
				>
					{t(area === 'admin' ? 'gaps.wishAll' : 'gaps.requestAll', { count: series.missing })}
				</button>
			{/if}
		</div>
	</div>

	{#if counted.length <= STRIP}
		<ol class="flex flex-wrap gap-1" aria-label={t('gaps.strip')}>
			{#each counted as volume (volume.book_id)}
				{@const label = `${numbered(volume)}: ${volume.title} (${stateLabel(volume)})`}
				<li>
					{#if area === 'app' && volume.asin}
						<a href={bookHref(volume.asin)} title={label} class={[place, placeClass(volume)]}>
							<span aria-hidden="true">{volume.position ?? '·'}</span>
							<span class="sr-only">{label}</span>
						</a>
					{:else}
						<span title={label} class={[place, placeClass(volume)]}>
							<span aria-hidden="true">{volume.position ?? '·'}</span>
							<span class="sr-only">{label}</span>
						</span>
					{/if}
				</li>
			{/each}
		</ol>
	{:else}
		<!-- A long series: places for 200 volumes would bury the page, a bar says the same. -->
		<div
			class="flex h-2 overflow-hidden rounded-full bg-surface-hover"
			role="img"
			aria-label={t('gaps.owned', { owned: series.owned, total: series.total })}
		>
			<span class="bg-fg-muted" style:width={percent(series.owned)}></span>
			<span class="bg-info" style:width={percent(series.wished)}></span>
		</div>
	{/if}

	{#if holes.length > 0 || later.length > 0}
		<p class="flex flex-wrap gap-x-4 gap-y-0.5 text-sm">
			{#if holes.length > 0}
				<span>
					<span class="font-semibold">{t('gaps.holesAt')}</span>
					{positionRanges(holes.map((volume) => volume.position))}
				</span>
			{/if}
			{#if later.length > 0}
				<span class="text-fg-muted">
					{t('gaps.laterAt')}
					{positionRanges(later.map((volume) => volume.position))}
				</span>
			{/if}
		</p>
	{/if}

	{#if problems[seriesKey] || problems[holesKey]}
		<p class="text-sm text-danger" role="alert">{problems[seriesKey] ?? problems[holesKey]}</p>
	{/if}

	{#if open.length > 0}
		<ul class="grid gap-2.5">
			{#each listed as volume (volume.book_id)}
				{@const key = volumeKey(volume)}
				{@const progress = volume.hit?.wish ? (volume.hit.progress ?? null) : null}
				<!-- The request app: what this tab learnt on the book goes before what the card loaded. -->
				{@const seen = area === 'app' ? volume.hit : null}
				{@const known = seen ? wishOf(seen) : null}
				<li class="flex flex-wrap items-center gap-x-3 gap-y-1">
					<Cover
						url={volume.hit?.cover_url ?? null}
						size="sm"
						progress={progress ? barFraction(progress) : null}
					/>
					<div class="min-w-0 flex-1 basis-40">
						<p class="text-sm leading-snug">
							<span class="text-fg-muted">{numbered(volume)}</span>
							<span class="text-fg-faint" aria-hidden="true">·</span>
							{#if area === 'app' && volume.asin}
								<a href={bookHref(volume.asin)} class="font-semibold hover:underline">
									{volume.title}
								</a>
							{:else}
								<span class="font-semibold">{volume.title}</span>
							{/if}
						</p>
						{#if volume.announced && volume.release_date}
							<p class="text-xs text-fg-faint">
								{isUndated(volume.release_date)
									? t('gaps.releaseOpen')
									: t('gaps.releaseOn', { date: formatDate(volume.release_date, i18n.locale) })}
							</p>
						{/if}
					</div>
					{#if area === 'app'}
						<!-- No button: the title opens the book, where it is asked for. -->
						{#if known}
							{@const standing = portalState(
								{
									status: known.status,
									progress: sameWish(known, volume.hit?.wish ?? null) ? progress : null,
									releaseDate: volume.hit?.release_date ?? null,
									asksYou: wishAsks(known)
								},
								i18n.locale
							)}
							{#if standing}<StateWord {standing} />{/if}
						{:else if volume.state === 'wished' && !(seen && knownWishes.get(seen.asin) === null)}
							<!-- Asked for, but how far is not known here: a fact, not a state word. -->
							<span class="text-sm text-fg-muted">{t('portal.requestedShort')}</span>
						{/if}
					{:else if progress}
						<StatusBadge label={t(stageLabel[progress.stage])} tone={stageTone(progress)} />
					{:else if volume.hit?.wish}
						<WishRefBadge wish={volume.hit.wish} />
					{:else if volume.state === 'wished'}
						<StatusBadge label={t(wishedLabel)} tone="busy" />
					{:else if mayVolume}
						<button
							type="button"
							onclick={() => onvolume(series, volume, key)}
							disabled={busy !== null}
							class={small}
						>
							{t('catalog.wish')}
						</button>
					{/if}
					{#if problems[key]}
						<p class="w-full text-xs text-danger" role="alert">{problems[key]}</p>
					{/if}
				</li>
			{/each}
		</ul>
		{#if open.length > SHOWN}
			<button type="button" onclick={() => (all = !all)} class="justify-self-start text-sm link">
				{all ? t('gaps.showLess') : t('gaps.showAll', { count: open.length })}
			</button>
		{/if}
	{/if}

	{#if series.unknown_positions.length > 0}
		<p class="text-xs text-fg-faint">
			{t(area === 'admin' ? 'gaps.unknown' : 'portal.gaps.unknown', {
				positions: positionRanges(series.unknown_positions, 8)
			})}
		</p>
	{/if}
	{#if series.volumes_checked_at === null}
		<p class="text-xs text-fg-faint">{t('gaps.unchecked')}</p>
	{/if}
</li>
