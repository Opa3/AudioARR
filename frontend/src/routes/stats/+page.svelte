<script lang="ts">
	import { resolve } from '$app/paths';
	import { problemOf } from '#lib/api/problems.ts';
	import {
		getListening,
		getStats,
		type ListeningFigures,
		type RankedName,
		type Share,
		type Stats
	} from '#lib/api/stats.ts';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import {
		durationParts,
		formatBytes,
		formatDateTime,
		formatRelative,
		formatShare
	} from '#lib/format.ts';
	import { hasMessage, i18n, t } from '#lib/i18n/index.svelte.ts';
	import BarList from '#lib/stats/BarList.svelte';
	import DiskMeter from '#lib/stats/DiskMeter.svelte';
	import MonthlyBars from '#lib/stats/MonthlyBars.svelte';
	import StatTile from '#lib/stats/StatTile.svelte';
	import StatsTabs from '#lib/stats/StatsTabs.svelte';
	import { formatCount, formatHours, formatRatio, type BarRow } from '#lib/stats/figures.ts';
	import { RefreshCw } from '@lucide/svelte';
	import { onMount } from 'svelte';

	let stats = $state<Stats | null>(null);
	let problem = $state<string | null>(null);
	let loading = $state(true);
	let listening = $state<ListeningFigures | null>(null);
	let listeningProblem = $state<string | null>(null);
	let listeningLoading = $state(true);

	async function loadStats(): Promise<void> {
		loading = true;
		try {
			stats = await getStats();
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			loading = false;
		}
	}

	async function loadListening(refresh = false): Promise<void> {
		listeningLoading = true;
		try {
			listening = await getListening(refresh);
			listeningProblem = null;
		} catch (cause) {
			listeningProblem = problemOf(cause).message ?? t('error.network');
		} finally {
			listeningLoading = false;
		}
	}

	function reload(): void {
		void loadStats();
		void loadListening(true);
	}

	onMount(() => {
		void loadStats();
		void loadListening();
	});

	const locale = $derived(i18n.locale);
	const count = (value: number) => formatCount(value, locale);
	const hours = (seconds: number) => t('stats.hours', { count: formatHours(seconds, locale) });
	const bytes = (value: number) => formatBytes(value, locale);
	/** Long spans in days: "213 T 4 Std". */
	const duration = (seconds: number) =>
		durationParts(seconds)
			.map((part) => t(part.key, { count: count(part.count) }))
			.join(' ');

	const libraryDisk = $derived(stats?.disks.find((disk) => disk.uses.includes('library')) ?? null);

	function shareLabel(kind: 'format' | 'language', key: string | null): string {
		if (key === null) return t('stats.library.unknown');
		if (kind === 'language') {
			const name = `settings.language.${key}`;
			return hasMessage(name) ? t(name) : key;
		}
		return key.toUpperCase();
	}

	function shareRows(kind: 'format' | 'language', shares: Share[]): BarRow[] {
		return shares.map((share) => ({
			key: share.key ?? '',
			label: shareLabel(kind, share.key),
			value: share.size_bytes,
			display: bytes(share.size_bytes),
			detail: t('stats.library.shareDetail', {
				items: count(share.items),
				hours: hours(share.duration_seconds)
			})
		}));
	}

	function rankRows(ranks: RankedName[]): BarRow[] {
		return ranks.map((rank) => ({
			key: rank.name,
			label: rank.name,
			value: rank.seconds,
			display: hours(rank.seconds),
			detail: t('stats.listening.rankDetail', {
				books: count(rank.books),
				listeners: count(rank.listeners)
			})
		}));
	}

	const listeningOk = $derived(listening?.status === 'ok' ? listening : null);

	const card =
		'grid grid-cols-[minmax(0,1fr)] gap-5 rounded-lg border border-border bg-surface-raised px-4 py-4 transition-opacity';
</script>

<PageHeader title={t('stats.title')}>
	{#snippet actions()}
		<button
			type="button"
			onclick={reload}
			disabled={loading || listeningLoading}
			class="flex items-center gap-2 rounded-md border border-border bg-surface-raised px-3 py-1.5 text-sm font-medium hover:bg-surface-sunken disabled:opacity-60"
		>
			<RefreshCw
				class={['size-4', (loading || listeningLoading) && 'animate-spin']}
				aria-hidden="true"
			/>
			{t('stats.refresh')}
		</button>
	{/snippet}
</PageHeader>

<div class="grid max-w-5xl grid-cols-[minmax(0,1fr)] gap-6 uw:max-w-none">
	<StatsTabs />

	{#if problem && !stats}
		<p role="alert" class="rounded-lg border border-border bg-surface-raised px-4 py-6 text-danger">
			{problem}
		</p>
	{:else if !stats}
		<p class="text-fg-muted">{t('common.loading')}</p>
	{:else}
		<!-- At a glance -->
		<div
			class={[
				'grid grid-cols-2 gap-3 transition-opacity md:grid-cols-4 uw:grid-cols-8',
				loading && 'opacity-60'
			]}
		>
			<StatTile
				label={t('stats.tile.books')}
				value={count(stats.library.items)}
				hint={t('stats.tile.managed', { count: count(stats.library.managed_items) })}
			/>
			<StatTile label={t('stats.tile.duration')} value={hours(stats.library.duration_seconds)} />
			<StatTile
				label={t('stats.tile.size')}
				value={bytes(stats.library.size_bytes)}
				aside={libraryDisk?.total_bytes
					? t('stats.tile.share', {
							percent: formatShare(stats.library.size_bytes / libraryDisk.total_bytes, locale),
							total: bytes(libraryDisk.total_bytes)
						})
					: undefined}
				hint={libraryDisk?.free_bytes != null
					? t('stats.tile.free', { free: bytes(libraryDisk.free_bytes) })
					: undefined}
			/>
			<StatTile
				label={t('stats.tile.listened')}
				value={listeningOk ? hours(listeningOk.total_seconds) : null}
				hint={listeningOk
					? t('stats.tile.listeners', { count: count(listeningOk.listeners.length) })
					: undefined}
			/>
			<StatTile
				label={t('stats.tile.requests')}
				value={count(stats.requests.totals.total)}
				hint={t('stats.tile.open', { count: count(stats.requests.totals.open) })}
			/>
			<StatTile label={t('stats.tile.fulfilled')} value={count(stats.requests.totals.fulfilled)} />
			<StatTile
				label={t('stats.tile.downloads')}
				value={count(stats.downloads.completed)}
				hint={t('stats.tile.active', { count: count(stats.downloads.active) })}
			/>
			<StatTile
				label={t('stats.tile.ratio')}
				value={stats.downloads.average_ratio === null
					? null
					: formatRatio(stats.downloads.average_ratio, locale)}
				hint={t('stats.tile.uploaded', { size: bytes(stats.downloads.uploaded_bytes) })}
			/>
		</div>
	{/if}

	<div class="uw-cards grid grid-cols-[minmax(0,1fr)] gap-6 [--uw-card:48rem]">
		{#if stats}
			<!-- Storage and library (AP-220) -->
			<section class={[card, loading && 'opacity-60']} aria-labelledby="storage-title">
				<div>
					<h2 id="storage-title" class="font-semibold">{t('stats.storage.title')}</h2>
					<p class="mt-0.5 text-sm text-fg-muted">
						{#if stats.library.scanned_at}
							{t('stats.library.scanned', {
								time: formatRelative(stats.library.scanned_at, locale)
							})}
						{:else}
							{t('stats.library.neverScanned')}
						{/if}
					</p>
				</div>

				<div class="grid gap-4 md:grid-cols-2">
					{#each stats.disks as disk (disk.paths.join('|'))}
						<DiskMeter {disk} />
					{/each}
				</div>

				<dl class="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
					<div>
						<dt class="text-fg-muted">{t('stats.library.managed')}</dt>
						<dd class="tabular-nums">
							{bytes(stats.library.managed_size_bytes)} · {count(stats.library.managed_items)}
						</dd>
					</div>
					<div>
						<dt class="text-fg-muted">{t('stats.library.existing')}</dt>
						<dd class="tabular-nums">
							{bytes(stats.library.size_bytes - stats.library.managed_size_bytes)} ·
							{count(stats.library.items - stats.library.managed_items)}
						</dd>
					</div>
					<div>
						<dt class="text-fg-muted">{t('stats.library.unmatched')}</dt>
						<dd class="tabular-nums">
							<a href={resolve('/library/unmatched')} class="link">
								{count(stats.library.unmatched_items)}
							</a>
						</dd>
					</div>
					<div>
						<dt class="text-fg-muted">{t('stats.library.average')}</dt>
						<dd class="tabular-nums">
							{stats.library.items > 0
								? bytes(stats.library.size_bytes / stats.library.items)
								: '–'}
						</dd>
					</div>
				</dl>

				<div class="grid gap-6 md:grid-cols-2">
					<BarList
						title={t('stats.library.formats')}
						rows={shareRows('format', stats.library.formats)}
					/>
					<BarList
						title={t('stats.library.languages')}
						rows={shareRows('language', stats.library.languages)}
					/>
				</div>

				{#if stats.library.largest.length > 0}
					<div class="grid gap-2">
						<h3 class="text-sm font-semibold">{t('stats.library.largest')}</h3>
						<div class="overflow-x-auto">
							<table class="w-full text-left text-sm">
								<thead class="text-xs text-fg-muted">
									<tr>
										<th scope="col" class="py-1 pr-3 font-medium">{t('stats.col.title')}</th>
										<th scope="col" class="py-1 pr-3 font-medium">{t('stats.col.format')}</th>
										<th scope="col" class="py-1 pr-3 text-right font-medium"
											>{t('stats.col.duration')}</th
										>
										<th scope="col" class="py-1 text-right font-medium">{t('stats.col.size')}</th>
									</tr>
								</thead>
								<tbody class="divide-y divide-border">
									{#each stats.library.largest as item (item.id)}
										<tr>
											<td class="max-w-80 py-1.5 pr-3">
												<span class="block truncate" title={item.path}>{item.title}</span>
											</td>
											<td class="py-1.5 pr-3 text-fg-muted">
												{item.audio_format ? item.audio_format.toUpperCase() : '–'}
											</td>
											<td class="py-1.5 pr-3 text-right tabular-nums">
												{item.duration_seconds !== null ? hours(item.duration_seconds) : '–'}
											</td>
											<td class="py-1.5 text-right tabular-nums">{bytes(item.size_bytes)}</td>
										</tr>
									{/each}
								</tbody>
							</table>
						</div>
					</div>
				{/if}
			</section>

			<!-- Requests (AP-221) -->
			<section class={[card, loading && 'opacity-60']} aria-labelledby="requests-title">
				<div>
					<h2 id="requests-title" class="font-semibold">{t('stats.requests.title')}</h2>
					<p class="mt-0.5 text-sm text-fg-muted">{t('stats.requests.help')}</p>
				</div>

				<dl class="grid grid-cols-2 gap-3 text-sm sm:grid-cols-5">
					{#each [['open', stats.requests.totals.open], ['awaiting', stats.requests.totals.awaiting_approval], ['fulfilled', stats.requests.totals.fulfilled], ['failed', stats.requests.totals.failed], ['cancelled', stats.requests.totals.cancelled]] as const as [key, value] (key)}
						<div>
							<dt class="text-fg-muted">{t(`stats.requests.${key}`)}</dt>
							<dd class="text-lg font-semibold">{count(value)}</dd>
						</div>
					{/each}
				</dl>

				{#if stats.requests.people.length === 0}
					<p class="text-sm text-fg-muted">{t('stats.requests.none')}</p>
				{:else}
					<div class="grid gap-2">
						<h3 class="text-sm font-semibold">{t('stats.requests.people')}</h3>
						<div class="overflow-x-auto">
							<table class="w-full text-left text-sm">
								<thead class="text-xs text-fg-muted">
									<tr>
										<th scope="col" class="py-1 pr-3 font-medium">{t('stats.col.person')}</th>
										<th scope="col" class="py-1 pr-3 text-right font-medium"
											>{t('stats.col.total')}</th
										>
										<th scope="col" class="py-1 pr-3 text-right font-medium"
											>{t('stats.requests.fulfilled')}</th
										>
										<th scope="col" class="py-1 pr-3 text-right font-medium"
											>{t('stats.requests.open')}</th
										>
										<th scope="col" class="py-1 pr-3 text-right font-medium"
											>{t('stats.requests.failed')}</th
										>
										<th scope="col" class="py-1 text-right font-medium">{t('stats.col.last')}</th>
									</tr>
								</thead>
								<tbody class="divide-y divide-border">
									{#each stats.requests.people as person (person.login ?? '')}
										<tr>
											<td class="py-1.5 pr-3">
												{#if person.login === null}
													<span class="text-fg-muted">{t('stats.requests.automatic')}</span>
												{:else}
													{person.name ?? person.login}
													{#if person.name && person.name !== person.login}
														<span class="text-fg-muted">({person.login})</span>
													{/if}
												{/if}
											</td>
											<td class="py-1.5 pr-3 text-right tabular-nums">{count(person.total)}</td>
											<td class="py-1.5 pr-3 text-right tabular-nums">{count(person.fulfilled)}</td>
											<td class="py-1.5 pr-3 text-right tabular-nums">{count(person.open)}</td>
											<td class="py-1.5 pr-3 text-right tabular-nums">{count(person.failed)}</td>
											<td class="py-1.5 text-right whitespace-nowrap text-fg-muted">
												{#if person.last_at}
													<span title={formatDateTime(person.last_at, locale)}>
														{formatRelative(person.last_at, locale)}
													</span>
												{/if}
											</td>
										</tr>
									{/each}
								</tbody>
							</table>
						</div>
					</div>
				{/if}

				<div class="grid gap-6 md:grid-cols-2">
					<MonthlyBars
						title={t('stats.requests.months')}
						months={stats.requests.months.map((entry) => ({
							month: entry.month,
							value: entry.count
						}))}
						format={count}
					/>
					<MonthlyBars
						title={t('stats.imports.months')}
						months={stats.imports.months.map((entry) => ({
							month: entry.month,
							value: entry.count
						}))}
						format={count}
					/>
				</div>
				<p class="text-sm text-fg-muted">
					{t('stats.imports.summary', {
						completed: count(stats.imports.completed),
						attention: count(stats.imports.needs_attention),
						failed: count(stats.imports.failed),
						running: count(stats.imports.running)
					})}
				</p>
			</section>

			<!-- Downloads (AP-221) -->
			<section class={[card, loading && 'opacity-60']} aria-labelledby="downloads-title">
				<h2 id="downloads-title" class="font-semibold">{t('stats.downloads.title')}</h2>

				{#if stats.downloads.total === 0}
					<p class="text-sm text-fg-muted">{t('stats.downloads.none')}</p>
				{:else}
					<dl class="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
						<div>
							<dt class="text-fg-muted">{t('stats.downloads.downloaded')}</dt>
							<dd class="font-semibold tabular-nums">{bytes(stats.downloads.downloaded_bytes)}</dd>
						</div>
						<div>
							<dt class="text-fg-muted">{t('stats.downloads.uploaded')}</dt>
							<dd class="font-semibold tabular-nums">{bytes(stats.downloads.uploaded_bytes)}</dd>
						</div>
						<div>
							<dt class="text-fg-muted">{t('stats.downloads.seedTime')}</dt>
							<dd class="font-semibold tabular-nums">
								{duration(stats.downloads.seeding_seconds)}
							</dd>
						</div>
						<div>
							<dt class="text-fg-muted">{t('stats.downloads.seeding')}</dt>
							<dd class="font-semibold tabular-nums">{count(stats.downloads.seeding)}</dd>
						</div>
						<div>
							<dt class="text-fg-muted">{t('stats.downloads.total')}</dt>
							<dd class="font-semibold tabular-nums">{count(stats.downloads.total)}</dd>
						</div>
						<div>
							<dt class="text-fg-muted">{t('stats.downloads.automatic')}</dt>
							<dd class="font-semibold tabular-nums">{count(stats.downloads.automatic)}</dd>
						</div>
						<div>
							<dt class="text-fg-muted">{t('stats.downloads.active')}</dt>
							<dd class="font-semibold tabular-nums">{count(stats.downloads.active)}</dd>
						</div>
						<div>
							<dt class="text-fg-muted">{t('stats.downloads.failed')}</dt>
							<dd
								class={['font-semibold tabular-nums', stats.downloads.failed > 0 && 'text-danger']}
							>
								{count(stats.downloads.failed)}
							</dd>
						</div>
					</dl>

					<div class="grid gap-6 md:grid-cols-2">
						<BarList
							title={t('stats.downloads.indexers')}
							rows={stats.downloads.indexers.map((share) => ({
								key: share.name ?? '',
								label: share.name ?? t('stats.downloads.unknownIndexer'),
								value: share.downloads,
								display: count(share.downloads),
								detail: bytes(share.size_bytes)
							}))}
						/>
						<MonthlyBars
							title={t('stats.downloads.months')}
							months={stats.downloads.months.map((entry) => ({
								month: entry.month,
								value: entry.downloads
							}))}
							format={count}
						/>
					</div>
				{/if}
			</section>
		{/if}

		<!-- Listening in Audiobookshelf (AP-222) -->
		<section
			class={[card, listeningLoading && listening && 'opacity-60']}
			aria-labelledby="listening-title"
			aria-busy={listeningLoading}
		>
			<div>
				<h2 id="listening-title" class="font-semibold">{t('stats.listening.title')}</h2>
				<p class="mt-0.5 text-sm text-fg-muted">
					{t('stats.listening.help')}
					{#if listening?.loaded_at}
						<span title={formatDateTime(listening.loaded_at, locale)}>
							{t('stats.listening.loaded', { time: formatRelative(listening.loaded_at, locale) })}
						</span>
					{/if}
				</p>
			</div>

			{#if listeningProblem && !listening}
				<p role="alert" class="text-sm text-danger">{listeningProblem}</p>
			{:else if !listening}
				<p class="text-sm text-fg-muted">{t('stats.listening.loading')}</p>
			{:else if listening.status !== 'ok'}
				<div class="grid justify-items-start gap-2 text-sm">
					<p class={listening.status === 'unavailable' ? 'text-danger' : 'text-fg-muted'}>
						{listening.message}
					</p>
					<a href={resolve('/settings/connections')} class="link">
						{t('stats.listening.settings')}
					</a>
				</div>
			{:else if listening.listeners.length === 0}
				<p class="text-sm text-fg-muted">{t('stats.listening.none')}</p>
			{:else}
				{#if listening.failed_accounts > 0}
					<p class="text-sm text-warn">
						{t('stats.listening.failed', { count: count(listening.failed_accounts) })}
					</p>
				{/if}

				<div class="overflow-x-auto">
					<table class="w-full text-left text-sm">
						<caption class="mb-2 text-left text-sm font-medium"
							>{t('stats.listening.people')}</caption
						>
						<thead class="text-xs text-fg-muted">
							<tr>
								<th scope="col" class="py-1 pr-3 font-medium">{t('stats.col.account')}</th>
								<th scope="col" class="py-1 pr-3 font-medium">{t('stats.col.login')}</th>
								<th scope="col" class="py-1 pr-3 text-right font-medium"
									>{t('stats.col.listened')}</th
								>
								<th scope="col" class="py-1 pr-3 text-right font-medium">{t('stats.col.recent')}</th
								>
								<th scope="col" class="py-1 text-right font-medium">{t('stats.col.books')}</th>
							</tr>
						</thead>
						<tbody class="divide-y divide-border">
							{#each listening.listeners as listener (listener.abs_user_id)}
								<tr>
									<td class="py-1.5 pr-3">{listener.username}</td>
									<td class="py-1.5 pr-3">
										{#if listener.login}
											{listener.name ?? listener.login}
										{:else}
											<span class="text-fg-muted">{t('stats.listening.notLinked')}</span>
										{/if}
									</td>
									<td class="py-1.5 pr-3 text-right tabular-nums">{hours(listener.seconds)}</td>
									<td class="py-1.5 pr-3 text-right tabular-nums">
										{hours(listener.recent_seconds)}
									</td>
									<td class="py-1.5 text-right tabular-nums">{count(listener.books)}</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>

				<div class="grid gap-6 md:grid-cols-2">
					<BarList title={t('stats.listening.authors')} rows={rankRows(listening.authors)} />
					<BarList
						title={t('stats.listening.books')}
						rows={listening.books.map((book) => ({
							key: book.library_item_id,
							label: book.title,
							value: book.seconds,
							display: hours(book.seconds),
							detail: [
								book.authors.join(', '),
								t('stats.listening.listeners', {
									count: count(book.listeners)
								})
							]
								.filter(Boolean)
								.join(' · ')
						}))}
					/>
					<BarList title={t('stats.listening.narrators')} rows={rankRows(listening.narrators)} />
					<MonthlyBars
						title={t('stats.listening.months')}
						months={listening.months.map((entry) => ({
							month: entry.month,
							value: entry.seconds / 3600
						}))}
						format={(value) => formatHours(value * 3600, locale)}
					/>
				</div>
			{/if}
		</section>
	</div>
</div>
