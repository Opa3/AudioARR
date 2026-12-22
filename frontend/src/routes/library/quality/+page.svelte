<script lang="ts">
	import { resolve } from '$app/paths';
	import { problemOf } from '#lib/api/problems.ts';
	import type { AudioFormat } from '#lib/api/qualityProfiles.ts';
	import {
		listUpgrades,
		scanUpgrades,
		skipUpgrade,
		upgradeReasons,
		upgradeStates,
		upgradeTotal,
		type UpgradeEntry,
		type UpgradeFilter,
		type UpgradeList,
		type UpgradeReason,
		type UpgradeState
	} from '#lib/api/upgrades.ts';
	import { createWish } from '#lib/api/wishes.ts';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { formatRelative } from '#lib/format.ts';
	import { i18n, t, type MessageKey } from '#lib/i18n/index.svelte.ts';
	import Cover from '#lib/wishes/Cover.svelte';
	import StatusBadge from '#lib/wishes/StatusBadge.svelte';
	import type { Tone } from '#lib/wishes/labels.ts';
	import { ArrowLeft, Search } from '@lucide/svelte';

	const PAGE = 100;

	const stateLabel: Record<UpgradeState, MessageKey> = {
		waiting: 'quality.state.waiting',
		running: 'quality.state.running',
		checked: 'quality.state.checked',
		blocked: 'quality.state.blocked',
		skipped: 'quality.state.skipped'
	};
	const stateTone: Record<UpgradeState, Tone> = {
		waiting: 'warn',
		running: 'busy',
		checked: 'muted',
		blocked: 'muted',
		skipped: 'muted'
	};
	const reasonLabel: Record<UpgradeReason, MessageKey> = {
		abridged: 'quality.reason.abridged',
		format: 'quality.reason.format',
		bitrate: 'quality.reason.bitrate'
	};
	const formatLabel: Record<AudioFormat, MessageKey> = {
		m4b: 'profiles.format.m4b',
		m4a: 'profiles.format.m4a',
		mp3: 'profiles.format.mp3',
		flac: 'profiles.format.flac',
		opus: 'profiles.format.opus',
		ogg: 'profiles.format.ogg',
		other: 'profiles.format.other'
	};

	let query = $state('');
	let view = $state<UpgradeState | ''>('');
	let reason = $state<UpgradeReason | ''>('');
	let list = $state<UpgradeList | null>(null);
	let loadingMore = $state(false);
	let problem = $state<string | null>(null);
	let scanning = $state(false);
	let notice = $state<string | null>(null);
	let actionProblem = $state<string | null>(null);
	/** Folders an action runs for. */
	let busy = $state<number[]>([]);

	function filter(offset = 0): UpgradeFilter {
		return {
			state: view || undefined,
			reason: reason || undefined,
			q: query.trim() || undefined,
			limit: PAGE,
			offset
		};
	}

	async function load(): Promise<void> {
		try {
			list = await listUpgrades(filter());
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	async function loadMore(): Promise<void> {
		if (!list) return;
		loadingMore = true;
		try {
			const more = await listUpgrades(filter(list.items.length));
			const known = new Set(list.items.map((entry) => entry.library_item_id));
			list.items.push(...more.items.filter((entry) => !known.has(entry.library_item_id)));
			list.total = more.total;
			list.counts = more.counts;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			loadingMore = false;
		}
	}

	function submit(event: SubmitEvent): void {
		event.preventDefault();
		void load();
	}

	function pick(state: UpgradeState | ''): void {
		view = state;
		void load();
	}

	void load();

	async function act(entry: UpgradeEntry, action: () => Promise<unknown>): Promise<void> {
		busy.push(entry.library_item_id);
		actionProblem = null;
		try {
			await action();
			await load();
		} catch (cause) {
			actionProblem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = busy.filter((id) => id !== entry.library_item_id);
		}
	}

	async function scan(): Promise<void> {
		scanning = true;
		actionProblem = null;
		notice = null;
		try {
			await scanUpgrades();
			notice = t('quality.scanStarted');
			// The run takes a moment per book: look again a few times.
			for (const wait of [5_000, 15_000, 30_000]) setTimeout(load, wait);
		} catch (cause) {
			actionProblem = problemOf(cause).message ?? t('error.network');
		} finally {
			scanning = false;
		}
	}

	function has(entry: UpgradeEntry): string {
		const parts = [
			entry.audio_format ? t(formatLabel[entry.audio_format]) : t('quality.formatUnknown')
		];
		if (entry.bitrate_kbps) parts.push(t('quality.kbps', { kbps: entry.bitrate_kbps }));
		if (entry.abridged) parts.push(t('quality.abridged'));
		return parts.join(', ');
	}

	function wants(entry: UpgradeEntry): string {
		const parts: string[] = [];
		if (entry.target_format) parts.push(t(formatLabel[entry.target_format]));
		if (entry.target_bitrate_kbps)
			parts.push(t('quality.fromKbps', { kbps: entry.target_bitrate_kbps }));
		if (entry.target_unabridged) parts.push(t('quality.unabridged'));
		return parts.join(', ');
	}

	function byline(entry: UpgradeEntry): string {
		const series = entry.book.series.find((link) => link.is_primary) ?? entry.book.series[0];
		const volume = series
			? series.position
				? t('edition.seriesVolume', { series: series.name, position: series.position })
				: series.name
			: null;
		return [entry.book.authors.map((author) => author.name).join(', '), volume]
			.filter(Boolean)
			.join(' · ');
	}

	const total = $derived(list ? upgradeTotal(list.counts) : 0);
	const inputClass = 'rounded-md border border-border bg-surface px-3 py-1.5 text-sm';
	const buttonClass =
		'rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken disabled:opacity-50';
	const smallButton =
		'rounded-md border border-border px-2 py-1 text-xs hover:bg-surface-sunken disabled:opacity-50';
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

<PageHeader title={t('quality.title')}>
	{#snippet actions()}
		<button
			type="button"
			onclick={scan}
			disabled={scanning || total === 0}
			title={t('quality.scanHelp')}
			class={buttonClass}
		>
			{t('quality.scan')}
		</button>
	{/snippet}
</PageHeader>

<div class="grid max-w-4xl grid-cols-1 gap-4 uw:max-w-none">
	<p class="text-fg-muted">{t('quality.help')}</p>

	{#if list}
		<div class="grid gap-1 rounded-lg border border-border bg-surface-raised px-4 py-3 text-sm">
			<p>
				{list.automatic
					? t('quality.automaticOn', { perDay: list.books_per_day, today: list.checked_today })
					: t('quality.automaticOff')}
			</p>
			{#if list.only_free}<p class="text-fg-muted">{t('quality.onlyFree')}</p>{/if}
			<a href={resolve('/settings/search')} class="justify-self-start link">
				{t('quality.settings')}
			</a>
		</div>
	{/if}

	{#if notice}<p class="text-sm text-ok" role="status">{notice}</p>{/if}
	{#if actionProblem}<p class="text-sm text-danger" role="alert">{actionProblem}</p>{/if}

	<div class="flex flex-wrap items-center gap-x-6 border-b border-border">
		<div
			class="-mb-px flex min-w-0 flex-[1_1_24rem] gap-x-6 overflow-x-auto"
			role="group"
			aria-label={t('quality.stateFilter')}
		>
			{#each ['', ...upgradeStates] as const as name (name)}
				<button
					type="button"
					onclick={() => pick(name)}
					aria-pressed={view === name}
					class={[
						'inline-flex h-10.5 shrink-0 items-center gap-1.5 border-b-2 text-sm font-semibold whitespace-nowrap',
						view === name ? 'border-fg text-fg' : 'border-transparent text-fg-muted hover:text-fg'
					]}
				>
					{name ? t(stateLabel[name]) : t('quality.stateAll')}
					{#if list}
						<span class="text-[0.78125rem] font-medium text-fg-faint tabular-nums">
							{name ? list.counts[name] : total}
						</span>
					{/if}
				</button>
			{/each}
		</div>
	</div>

	<div class="flex flex-wrap items-center gap-2">
		<form onsubmit={submit} class="flex min-w-0 flex-1 basis-64 gap-2" role="search">
			<label class="sr-only" for="quality-query">{t('quality.search')}</label>
			<input
				id="quality-query"
				type="search"
				bind:value={query}
				maxlength="200"
				placeholder={t('quality.search')}
				autocomplete="off"
				class={[inputClass, 'min-w-0 flex-1']}
			/>
			<button
				type="submit"
				aria-label={t('catalog.search')}
				class="rounded-md border border-border px-3 py-1.5 text-fg-muted hover:bg-surface-sunken hover:text-fg"
			>
				<Search class="size-4" aria-hidden="true" />
			</button>
		</form>
		<label class="sr-only" for="quality-reason">{t('quality.reasonFilter')}</label>
		<select id="quality-reason" bind:value={reason} onchange={() => load()} class={inputClass}>
			<option value="">{t('quality.reasonAll')}</option>
			{#each upgradeReasons as choice (choice)}
				<option value={choice}>{t(reasonLabel[choice])}</option>
			{/each}
		</select>
	</div>

	{#if problem}
		<p class="text-danger" role="alert">{problem}</p>
	{:else if list === null}
		<p class="text-fg-muted">{t('common.loading')}</p>
	{:else if list.items.length === 0}
		<p class="rounded-lg border border-dashed border-border px-4 py-8 text-center text-fg-muted">
			{total === 0 ? t('quality.empty') : t('quality.emptyFilter')}
		</p>
	{:else}
		<p class="text-sm text-fg-muted">{t('quality.count', { count: list.total })}</p>
		<ul class="uw-rows divide-y divide-border rounded-lg border border-border bg-surface-raised">
			{#each list.items as entry (entry.library_item_id)}
				{@const working = busy.includes(entry.library_item_id)}
				<li class="flex flex-wrap gap-3 px-4 py-3">
					<Cover url={entry.book.cover_url} size="sm" />
					<div class="grid min-w-0 flex-[1_1_16rem] content-start gap-0.5">
						<p class="font-medium break-words">
							{entry.book.title}{#if entry.book.subtitle}<span class="font-normal text-fg-muted"
									>: {entry.book.subtitle}</span
								>{/if}
						</p>
						{#if byline(entry)}
							<p class="text-sm break-words text-fg-muted">{byline(entry)}</p>
						{/if}
						<dl class="mt-1 grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-0.5 text-sm">
							<dt class="text-fg-muted">{t('quality.has')}</dt>
							<dd>
								{has(entry)}
								<span class="text-fg-muted">
									({entry.reasons.map((name) => t(reasonLabel[name])).join(', ')})
								</span>
							</dd>
							<dt class="text-fg-muted">{t('quality.wants')}</dt>
							<dd>
								{wants(entry)}
								{#if entry.profile}
									<span class="text-fg-muted">
										· {t('quality.profile', { name: entry.profile })}
									</span>
								{/if}
							</dd>
						</dl>
						<p class="text-xs break-all text-fg-muted">{entry.path}</p>
						{#if entry.obstacle}
							<p class="text-sm text-fg-muted">{t(`quality.obstacle.${entry.obstacle}`)}</p>
						{/if}
						{#if entry.checked_at && entry.outcome}
							<p class="text-sm text-fg-muted">
								{entry.outcome === 'wished'
									? t('quality.checkedWished', {
											when: formatRelative(entry.checked_at, i18n.locale)
										})
									: t('quality.checkedNothing', {
											when: formatRelative(entry.checked_at, i18n.locale),
											hits: entry.hits
										})}
							</p>
						{/if}
					</div>
					<div class="flex flex-[0_1_auto] flex-wrap content-start items-center justify-end gap-2">
						<StatusBadge label={t(stateLabel[entry.state])} tone={stateTone[entry.state]} />
						{#if entry.wish}
							<a href={resolve('/wishes/[id]', { id: String(entry.wish.id) })} class={smallButton}>
								{t('quality.toWish')}
							</a>
						{:else}
							<button
								type="button"
								onclick={() =>
									act(entry, () => createWish({ book_id: entry.book.id, upgrade: true }))}
								disabled={working}
								title={t('upgrade.help')}
								class={smallButton}
							>
								{t('upgrade.search')}
							</button>
							<button
								type="button"
								onclick={() => act(entry, () => skipUpgrade(entry.library_item_id, !entry.skip))}
								disabled={working}
								title={entry.skip ? undefined : t('quality.skipHelp')}
								class={smallButton}
							>
								{entry.skip ? t('quality.unskip') : t('quality.skip')}
							</button>
						{/if}
					</div>
				</li>
			{/each}
		</ul>
		{#if list.items.length < list.total}
			<button
				type="button"
				onclick={loadMore}
				disabled={loadingMore}
				class={['justify-self-start', buttonClass]}
			>
				{t('library.more')}
			</button>
		{/if}
	{/if}
</div>
