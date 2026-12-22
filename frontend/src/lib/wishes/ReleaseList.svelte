<script lang="ts">
	import { judgementOf, judgementTone, matchLabel } from '#lib/ai/advice.ts';
	import type { Download } from '#lib/api/activity.ts';
	import type { ReleaseAdvice } from '#lib/api/ai.ts';
	import { blockRelease } from '#lib/api/blocklist.ts';
	import type { Language } from '#lib/api/catalog.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { grabRelease, listReleases, searchReleases, type Release } from '#lib/api/wishes.ts';
	import LanguageBadge from '#lib/components/LanguageBadge.svelte';
	import { formatBytes, formatDate, formatPercent } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { ExternalLink, Search } from '@lucide/svelte';
	import { onMount, untrack } from 'svelte';
	import StatusBadge from './StatusBadge.svelte';
	import { kindLabel, toneText, type Tone } from './labels';

	let {
		wishId,
		language = null,
		canSearch,
		canGrab,
		autoSearch = false,
		onautosearch,
		blockedIds = [],
		blockVersion = 0,
		advice = null,
		current = null,
		ongrab,
		onblock
	}: {
		wishId: number;
		/** Language of the wish: releases in another language stand out. */
		language?: Language | null;
		/** The wish is open: searching is allowed. */
		canSearch: boolean;
		/** Picking by hand is allowed now. */
		canGrab: boolean;
		/** Search as soon as the hits are loaded ("Jetzt suchen"). */
		autoSearch?: boolean;
		/** ``autoSearch`` was taken up: the page forgets the request, so it can be asked again. */
		onautosearch?: () => void;
		/** Releases on the blocklist. */
		blockedIds?: number[];
		/** Changes when the blocklist changed: the rejections are loaded again. */
		blockVersion?: number;
		/** Second opinion of the AI on these hits, shown next to each hit. */
		advice?: ReleaseAdvice | null;
		/** The download of the wish that runs or waits finished in the download folder. */
		current?: Download | null;
		ongrab: (download: Download) => void;
		/** A release was blocked. */
		onblock?: () => void;
	} = $props();

	let releases = $state<Release[] | null>(null);
	let searching = $state(false);
	let searched = $state(false);
	let problem = $state<string | null>(null);
	let query = $state('');
	let grabbing = $state<number | null>(null);
	let confirming = $state<number | null>(null);
	let grabProblems = $state<Record<number, string>>({});
	let started = $state<number | null>(null);
	let showRejected = $state(false);
	let blocking = $state<number | null>(null);
	let confirmingBlock = $state<number | null>(null);

	async function reload(): Promise<void> {
		try {
			releases = await listReleases(wishId);
		} catch {
			// Keep the list that is shown.
		}
	}

	$effect(() => {
		if (blockVersion > 0) void reload();
	});

	async function block(release: Release): Promise<void> {
		if (confirmingBlock !== release.id) {
			confirmingBlock = release.id;
			return;
		}
		blocking = release.id;
		delete grabProblems[release.id];
		try {
			await blockRelease(release.id);
			releases = await listReleases(wishId);
			onblock?.();
		} catch (cause) {
			grabProblems[release.id] = problemOf(cause).message ?? t('error.network');
		} finally {
			blocking = null;
			confirmingBlock = null;
		}
	}

	onMount(async () => {
		try {
			releases = await listReleases(wishId);
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	});

	// Also while the page is open already: "Jetzt suchen" only changes its address.
	$effect(() => {
		if (!autoSearch || releases === null) return;
		untrack(() => {
			onautosearch?.();
			if (canSearch) void search();
		});
	});

	async function search(event?: SubmitEvent): Promise<void> {
		event?.preventDefault();
		if (searching) return;
		searching = true;
		problem = null;
		try {
			const terms = query.trim();
			releases = await searchReleases(wishId, terms.length >= 2 ? terms : undefined);
			searched = true;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			searching = false;
		}
	}

	/** A finished download of the wish is there: a release picked now replaces it. */
	const ready = $derived(current !== null && ['seeding', 'completed'].includes(current.stage));

	function isCurrent(release: Release): boolean {
		return current !== null && current.release_id === release.id;
	}

	async function grab(release: Release): Promise<void> {
		if ((!release.accepted || ready) && confirming !== release.id) {
			confirming = release.id;
			return;
		}
		grabbing = release.id;
		delete grabProblems[release.id];
		try {
			const download = await grabRelease(release.id, ready);
			release.downloaded = true;
			started = release.id;
			ongrab(download);
		} catch (cause) {
			grabProblems[release.id] = problemOf(cause).message ?? t('error.network');
		} finally {
			grabbing = null;
			confirming = null;
		}
	}

	function confidenceTone(confidence: number): Tone {
		if (confidence >= 0.9) return 'ok';
		if (confidence >= 0.6) return 'warn';
		return 'danger';
	}

	function facts(release: Release): string[] {
		const format = release.audio_format
			? [
					release.audio_format.toUpperCase(),
					release.bitrate_kbps && `${release.bitrate_kbps} kbit/s`
				]
					.filter(Boolean)
					.join(' ')
			: null;
		return [
			release.indexer_name,
			release.size_bytes !== null ? formatBytes(release.size_bytes, i18n.locale) : null,
			release.seeders !== null
				? t('release.peers', { seeders: release.seeders, leechers: release.leechers ?? 0 })
				: null,
			format,
			release.kind ? t(kindLabel[release.kind]) : null,
			release.abridged === true
				? t('edition.abridged')
				: release.abridged === false
					? t('edition.unabridged')
					: null,
			release.published_at ? formatDate(release.published_at, i18n.locale) : null
		].filter((fact): fact is string => typeof fact === 'string' && fact.length > 0);
	}

	const accepted = $derived(releases?.filter((release) => release.accepted) ?? []);
	const rejected = $derived(releases?.filter((release) => !release.accepted) ?? []);
	const shown = $derived(showRejected ? (releases ?? []) : accepted);
</script>

<section
	id="releases"
	class="grid gap-3 rounded-lg border border-border bg-surface-raised"
	aria-labelledby="releases-title"
>
	<header class="grid gap-3 border-b border-border px-4 py-3">
		<div>
			<h2 id="releases-title" class="font-semibold">{t('release.title')}</h2>
			<p class="text-sm text-fg-muted">{t('release.description')}</p>
		</div>
		{#if canSearch}
			<form onsubmit={search} class="flex flex-wrap gap-2">
				<label class="sr-only" for="release-query">{t('release.query')}</label>
				<input
					id="release-query"
					type="search"
					bind:value={query}
					maxlength="200"
					placeholder={t('release.queryPlaceholder')}
					autocomplete="off"
					class="min-w-0 flex-1 basis-56 rounded-md border border-border bg-surface px-3 py-1.5 text-sm"
				/>
				<button
					type="submit"
					disabled={searching}
					class="inline-flex items-center gap-1.5 rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50"
				>
					<Search class="size-4" aria-hidden="true" />
					{searching ? t('release.searching') : t('release.searchNow')}
				</button>
			</form>
		{/if}
		{#if problem}
			<p class="text-sm text-danger" role="alert">{problem}</p>
		{/if}
	</header>

	{#if releases === null}
		{#if !problem}<p class="px-4 pb-4 text-fg-muted">{t('common.loading')}</p>{/if}
	{:else if releases.length === 0}
		<p class="px-4 pb-4 text-fg-muted">
			{searched ? t('release.none') : t('release.notSearched')}
		</p>
	{:else}
		<p class="px-4 text-sm text-fg-muted" aria-live="polite">
			{t('release.count', { accepted: accepted.length, rejected: rejected.length })}
		</p>
		{#if ready && current}
			<p class="px-4 text-sm" role="status">{t('release.replaceHint', { name: current.name })}</p>
		{/if}
		<ul class="divide-y divide-border border-t border-border">
			{#each shown as release (release.id)}
				<li class="grid gap-1.5 px-4 py-3">
					<div class="flex flex-wrap items-start gap-x-3 gap-y-1">
						<LanguageBadge
							language={release.language}
							expected={release.fallback_language ?? language}
						/>
						<p class="min-w-0 flex-1 basis-64 font-medium break-words">
							{#if release.info_url}
								<a
									href={release.info_url}
									target="_blank"
									rel="external noreferrer"
									class="hover:underline"
								>
									{release.title}
									<ExternalLink class="inline size-3.5 text-fg-muted" aria-hidden="true" />
								</a>
							{:else}
								{release.title}
							{/if}
						</p>
						<div class="flex flex-wrap gap-1.5">
							{#if release.downloaded}
								<StatusBadge label={t('release.downloaded')} tone="busy" />
							{/if}
							{#if release.pack}
								<StatusBadge
									label={release.pack.length > 0
										? t('release.pack', {
												first: release.pack[0],
												last: release.pack[release.pack.length - 1]
											})
										: t('release.packUnknown')}
									tone="muted"
								/>
							{/if}
							{#if release.fallback_language}
								<StatusBadge label={t('release.fallback')} tone="warn" />
							{/if}
							{#if release.protocol === 'usenet'}
								<StatusBadge label={t('release.usenet')} tone="muted" />
							{/if}
							{#if release.freeleech}
								<StatusBadge label={t('release.freeleech')} tone="ok" />
							{/if}
							{#if advice?.recommended_release_id === release.id}
								<StatusBadge label={t('ai.advice.recommended')} tone="busy" />
							{/if}
							{#if blockedIds.includes(release.id)}
								<StatusBadge label={t('blocklist.blocked')} tone="warn" />
							{/if}
							<StatusBadge
								label={release.accepted ? t('release.accepted') : t('release.rejected')}
								tone={release.accepted ? 'ok' : 'danger'}
							/>
						</div>
					</div>
					<p class="text-xs text-fg-muted">{facts(release).join(' · ')}</p>
					<p class="text-sm">
						{#if release.score !== null}
							{t('release.score', { score: release.score })} ·
						{/if}
						<span class={toneText[confidenceTone(release.confidence)]}>
							{t('release.confidence', {
								percent: formatPercent(release.confidence, i18n.locale)
							})}
						</span>
					</p>
					{#if advice}
						{@const judgement = judgementOf(advice, release.id)}
						{#if judgement}
							<p class="text-sm">
								<span class={toneText[judgementTone(judgement)]}>
									{t('ai.advice.note', {
										verdict: [
											t(matchLabel[judgement.match]),
											judgement.fits_wish ? null : t('ai.advice.notFitting')
										]
											.filter(Boolean)
											.join(', ')
									})}
								</span>
								<span class="text-fg-muted"> · {judgement.reason}</span>
							</p>
						{/if}
					{/if}
					{#if release.rejections.length > 0}
						<ul class="list-inside list-disc text-sm text-danger">
							{#each release.rejections as reason, index (index)}
								<li>{reason}</li>
							{/each}
						</ul>
					{/if}
					{#if release.reasons.length > 0}
						<details class="text-sm">
							<summary class="cursor-pointer text-fg-muted hover:text-fg">
								{t('release.reasons')}
							</summary>
							<ul class="mt-1 grid gap-0.5">
								{#each release.reasons as part, index (index)}
									<li class="flex gap-2">
										<span
											class={[
												'w-12 shrink-0 text-right tabular-nums',
												part.points >= 0 ? 'text-ok' : 'text-danger'
											]}
										>
											{part.points > 0 ? `+${part.points}` : part.points}
										</span>
										<span>{part.reason}</span>
									</li>
								{/each}
							</ul>
						</details>
					{/if}
					{#if canGrab || !blockedIds.includes(release.id)}
						<div class="flex flex-wrap items-center gap-2">
							{#if canGrab && isCurrent(release)}
								<p class="text-sm text-fg-muted">
									{t(ready ? 'release.ready' : 'release.loadingNow')}
								</p>
							{:else if canGrab}
								<button
									type="button"
									onclick={() => grab(release)}
									disabled={grabbing !== null}
									class={[
										'rounded-md px-3 py-1.5 text-sm font-medium disabled:opacity-50',
										confirming === release.id && (ready || !release.accepted)
											? 'bg-danger text-accent-fg'
											: release.accepted
												? 'bg-accent text-accent-fg'
												: 'border border-border hover:bg-surface-sunken'
									]}
								>
									{grabbing === release.id
										? t('release.grabbing')
										: confirming === release.id
											? t(ready ? 'release.replaceConfirm' : 'release.grabRejectedConfirm')
											: ready
												? t(release.accepted ? 'release.replace' : 'release.replaceRejected')
												: t(release.accepted ? 'release.grab' : 'release.grabRejected')}
								</button>
								{#if confirming === release.id}
									<button
										type="button"
										onclick={() => (confirming = null)}
										class="rounded-md px-3 py-1.5 text-sm text-fg-muted hover:bg-surface-sunken"
									>
										{t('profiles.cancel')}
									</button>
								{/if}
							{/if}
							{#if !blockedIds.includes(release.id) && !isCurrent(release)}
								<button
									type="button"
									onclick={() => block(release)}
									disabled={blocking !== null}
									class={[
										'rounded-md px-3 py-1.5 text-sm disabled:opacity-50',
										confirmingBlock === release.id
											? 'border border-danger text-danger'
											: 'text-fg-muted hover:bg-surface-sunken'
									]}
								>
									{confirmingBlock === release.id
										? t('blocklist.blockConfirm')
										: t('blocklist.block')}
								</button>
							{/if}
						</div>
					{/if}
					{#if started === release.id}
						<p class="text-sm text-ok" role="status">{t('release.started')}</p>
					{/if}
					{#if grabProblems[release.id]}
						<p class="text-sm text-danger" role="alert">{grabProblems[release.id]}</p>
					{/if}
				</li>
			{/each}
		</ul>
		{#if rejected.length > 0}
			<div class="px-4 pb-3">
				<button type="button" onclick={() => (showRejected = !showRejected)} class="text-sm link">
					{showRejected
						? t('release.hideRejected')
						: t('release.showRejected', { count: rejected.length })}
				</button>
			</div>
		{:else}
			<div class="pb-1"></div>
		{/if}
	{/if}
</section>
