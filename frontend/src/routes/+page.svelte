<script lang="ts">
	import { resolve } from '$app/paths';
	import { health } from '#lib/admin/state.svelte.ts';
	import { getOverview, taskCount, type Overview } from '#lib/api/overview.ts';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { problemOf } from '#lib/api/problems.ts';
	import { wishTitle, type Wish } from '#lib/api/wishes.ts';
	import { formatBytes, formatPercent, formatRelative, formatShare } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { reloadOnLive } from '#lib/live.ts';
	import { checkName, checkStatusLabel, checkStatusTone } from '#lib/system/labels.ts';
	import { splitChecks } from '#lib/system/services.ts';
	import Cover from '#lib/wishes/Cover.svelte';
	import { toneDot, toneText } from '#lib/wishes/labels.ts';
	import { barFraction, etaText, stageLabel, stageTone } from '#lib/wishes/progress.ts';
	import StatusBadge from '#lib/wishes/StatusBadge.svelte';
	import { BookAudio, Check, Plus } from '@lucide/svelte';

	// The start page of the admin area (docs/oberflaeche.md): what waits for a person, what
	// AudioARR works on, and the installation at a glance. One request, kept current by the
	// live events.
	let overview = $state<Overview | null>(null);
	let problem = $state<string | null>(null);

	async function load(): Promise<void> {
		try {
			overview = await getOverview();
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	$effect(() => {
		void load();
		return reloadOnLive(() => void load(), {
			kinds: ['wish.', 'release.', 'download.', 'import.', 'm4b.', 'report.', 'library.']
		});
	});

	const today = $derived(
		new Intl.DateTimeFormat(i18n.locale, { weekday: 'long', day: 'numeric', month: 'long' }).format(
			new Date()
		)
	);

	function people(names: string[]): string {
		return new Intl.ListFormat(i18n.locale, { type: 'conjunction' }).format(names);
	}

	const approvalsNote = $derived.by(() => {
		const approvals = overview?.waiting.approvals;
		if (!approvals) return '';
		const parts: string[] = [];
		if (approvals.oldest_at) {
			parts.push(
				t('overview.approvals.oldest', { when: formatRelative(approvals.oldest_at, i18n.locale) })
			);
		}
		if (approvals.people.length > 0) {
			parts.push(t('overview.approvals.from', { people: people(approvals.people) }));
		}
		return parts.join(' ');
	});

	const reportNote = $derived.by(() => {
		const latest = overview?.waiting.reports.latest;
		if (!latest) return '';
		return t('overview.reports.latest', {
			title: latest.title,
			reason: t(`report.reason.${latest.reason}`),
			name: latest.reported_by
		});
	});
	const reportHref = $derived.by(() => {
		const reports = overview?.waiting.reports;
		return reports?.count === 1 && reports.latest
			? resolve('/reports/[id]', { id: String(reports.latest.id) })
			: resolve('/reports');
	});

	// The services as tags (name and version), and whatever is not in order below them: a service
	// that fails, but also space, backups and stuck jobs.
	const split = $derived(splitChecks(health.report?.checks ?? []));
	const serviceTags = $derived(split.services.filter((check) => check.status !== 'skipped'));
	const problems = $derived(
		[...split.services, ...split.own].filter(
			(check) => check.status === 'warning' || check.status === 'error'
		)
	);

	function percentOf(wish: Wish): number | null {
		return wish.progress ? barFraction(wish.progress) : null;
	}

	/** Under the title of a running wish: whose it is, and how long it still takes. */
	function runningNote(wish: Wish): string {
		const parts: string[] = [];
		if (wish.series && !wish.book) parts.push(t('overview.running.series'));
		parts.push(
			wish.requested_by
				? t('overview.running.by', { name: wish.requested_by })
				: t(`settings.language.${wish.language}`)
		);
		const eta = wish.progress?.eta_seconds ?? null;
		if (eta !== null) parts.push(etaText(eta, t));
		return parts.join(' · ');
	}

	const sectionTitle = 'title-section';
	const cardTitle = 'text-base leading-snug font-bold';
	const card = 'rounded-lg border border-border bg-surface-raised';
	const quietLink = 'text-[0.8125rem] font-semibold text-fg-muted hover:text-fg';
	const outline =
		'inline-flex h-9 min-w-32 items-center justify-center rounded-md border border-border-strong px-4 text-sm font-bold hover:bg-surface-hover';
	const primary =
		'inline-flex h-9 min-w-32 items-center justify-center rounded-md bg-accent px-4 text-sm font-bold text-accent-fg';
</script>

{#snippet task(
	count: number,
	title: string,
	note: string,
	href: string,
	label: string,
	main: boolean
)}
	<li class="flex flex-wrap items-center gap-x-5 gap-y-2.5 border-t border-border py-4">
		<span
			class="w-15 shrink-0 text-[2.5rem] leading-none font-extrabold tracking-tighter tabular-nums"
		>
			{count}
		</span>
		<div class="min-w-0 flex-[1_1_16rem]">
			<p class="leading-snug font-semibold">{title}</p>
			{#if note}<p class="mt-0.5 text-[0.84375rem] text-fg-muted">{note}</p>{/if}
		</div>
		<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -- resolved by the caller -->
		<a {href} class={[main ? primary : outline, 'max-sm:ml-20']}>{label}</a>
	</li>
{/snippet}

<PageHeader title={t('overview.title')} note={today}>
	{#snippet actions()}
		<a
			href={resolve('/wishes?add')}
			class="inline-flex h-9.5 items-center gap-1.5 rounded-md bg-accent px-4 text-sm font-bold text-accent-fg"
		>
			<Plus class="size-4" aria-hidden="true" />
			{t('overview.newWish')}
		</a>
	{/snippet}
</PageHeader>

{#if problem && !overview}
	<div class="grid justify-items-start gap-3" role="alert">
		<p class="text-danger">{problem}</p>
		<button
			type="button"
			onclick={load}
			class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg"
		>
			{t('common.retry')}
		</button>
	</div>
{:else if overview === null}
	<p class="text-fg-muted">{t('common.loading')}</p>
{:else}
	{@const waiting = overview.waiting}
	{@const tasks = taskCount(waiting)}
	{@const running = overview.running}
	<section
		class={[card, 'mb-8 max-w-[76rem] px-4.5 pt-3.5 pb-4 uw:max-w-none']}
		aria-labelledby="overview-services"
	>
		<div class="flex items-baseline gap-2 pb-3">
			<h2 id="overview-services" class={[cardTitle, 'flex-1']}>{t('overview.services')}</h2>
			<a href={resolve('/system')} class={quietLink}>{t('overview.services.more')}</a>
		</div>
		{#if health.report === null}
			<p class="text-[0.84375rem] text-fg-muted">
				{health.failed ? t('admin.health.unknown') : t('common.loading')}
			</p>
		{:else if serviceTags.length === 0 && problems.length === 0}
			<p class="text-[0.84375rem] text-fg-muted">{t('overview.services.none')}</p>
		{:else}
			<ul class="flex flex-wrap gap-2">
				{#each serviceTags as check (check.name)}
					{@const fine = check.status === 'ok'}
					<li
						class="inline-flex max-w-full min-w-0 items-center gap-2 rounded-md border border-border px-2.5 py-1.5 text-sm"
					>
						<span
							class={['size-2 shrink-0 rounded-full', toneDot[checkStatusTone[check.status]]]}
							aria-hidden="true"
						></span>
						<span class="truncate font-medium">{checkName(check.name)}</span>
						{#if fine}
							<span class="sr-only">{t(checkStatusLabel[check.status])}</span>
							{#if check.version}
								<span class="truncate text-fg-muted">{check.version}</span>
							{/if}
						{:else}
							<span class={['whitespace-nowrap', toneText[checkStatusTone[check.status]]]}>
								{t(checkStatusLabel[check.status])}
							</span>
						{/if}
					</li>
				{/each}
			</ul>
			{#if problems.length > 0}
				<!-- What is not in order says why, in full. -->
				<ul class={[serviceTags.length > 0 && 'mt-3', 'border-t border-border pt-1']}>
					{#each problems as check (check.name)}
						<li class="flex flex-wrap items-baseline gap-x-2.5 gap-y-0.5 py-1.5">
							<span
								class={[
									'size-[0.4375rem] shrink-0 translate-y-[-0.0625rem] rounded-full',
									toneDot[checkStatusTone[check.status]]
								]}
								role="img"
								aria-label={t(checkStatusLabel[check.status])}
							></span>
							<span class="shrink-0 font-semibold">{checkName(check.name)}</span>
							<span class="min-w-0 text-[0.8125rem] [overflow-wrap:anywhere] text-fg-muted">
								{check.message}
							</span>
						</li>
					{/each}
				</ul>
			{/if}
		{/if}
	</section>

	<div
		class="grid max-w-[76rem] items-start gap-x-10 gap-y-8 xl:grid-cols-[minmax(0,1fr)_21rem] uw:max-w-none uw:grid-cols-[minmax(0,1fr)_28rem]"
	>
		<div class="grid min-w-0 gap-9 uw:grid-cols-2 uw:items-start uw:gap-x-10">
			<section aria-labelledby="overview-waiting" data-tour="overview-waiting">
				<div class="flex flex-wrap items-baseline gap-x-3 gap-y-1 pb-3">
					<h2 id="overview-waiting" class={sectionTitle}>{t('overview.waiting')}</h2>
					{#if tasks > 0}
						<span class="text-[0.84375rem] text-fg-faint">
							{t('overview.waiting.open', { count: tasks })}
						</span>
					{/if}
				</div>
				{#if tasks === 0}
					<p class="flex items-center gap-2.5 border-y border-border py-5 text-fg-muted">
						<Check class="size-[1.125rem] shrink-0 text-ok" aria-hidden="true" />
						{t('overview.waiting.none')}
					</p>
				{:else}
					<ul class="border-b border-border">
						{#if waiting.approvals.count > 0}
							{@render task(
								waiting.approvals.count,
								t('overview.approvals'),
								approvalsNote,
								resolve('/wishes?view=awaiting'),
								t('overview.approvals.go'),
								true
							)}
						{/if}
						{#if waiting.attention > 0}
							{@render task(
								waiting.attention,
								t('overview.attention'),
								t('overview.attention.help'),
								resolve('/wishes?view=attention'),
								t('overview.attention.go'),
								false
							)}
						{/if}
						{#if waiting.reports.count > 0}
							{@render task(
								waiting.reports.count,
								t('overview.reports'),
								reportNote,
								reportHref,
								t('overview.reports.go'),
								false
							)}
						{/if}
						{#if waiting.proposals > 0}
							{@render task(
								waiting.proposals,
								t('overview.proposals'),
								t('overview.proposals.help'),
								resolve('/library/swipe'),
								t('swipe.title'),
								false
							)}
						{/if}
					</ul>
				{/if}
			</section>

			<section aria-labelledby="overview-running">
				<div class="flex flex-wrap items-baseline gap-x-3 gap-y-1 pb-3">
					<h2 id="overview-running" class={sectionTitle}>{t('overview.running')}</h2>
					<span class="flex-1 text-[0.84375rem] text-fg-faint">
						{#if running.total > running.wishes.length}
							{t('overview.running.shown', {
								shown: running.wishes.length,
								total: running.total
							})}
						{/if}
					</span>
					<a href={resolve('/activity')} class={quietLink}>{t('overview.running.all')}</a>
				</div>
				{#if running.wishes.length === 0}
					<p class="border-y border-border py-5 text-fg-muted">{t('overview.running.none')}</p>
				{:else}
					<!-- A row is one line where the list is wide enough for it, and two lines elsewhere:
					     the width of the list counts, since the page has one or two columns. -->
					<ul class="@container border-b border-border">
						{#each running.wishes as wish (wish.id)}
							{@const progress = wish.progress ?? null}
							{@const fraction = percentOf(wish)}
							<li class="border-t border-border">
								<a
									href={resolve('/wishes/[id]', { id: String(wish.id) })}
									class="grid grid-cols-[8.5rem_minmax(0,1fr)_2.75rem] items-center gap-x-3.5 gap-y-2 py-2.5 hover:bg-surface-hover/50 @2xl:grid-cols-[minmax(0,2.5fr)_9rem_minmax(5rem,1fr)_2.75rem]"
								>
									<span class="col-span-full flex min-w-0 items-center gap-3.5 @2xl:col-span-1">
										<Cover url={wish.book?.cover_url ?? null} size="sm" />
										<span class="grid min-w-0">
											<span class="truncate font-semibold">{wishTitle(wish)}</span>
											<span class="truncate text-[0.8125rem] text-fg-muted"
												>{runningNote(wish)}</span
											>
										</span>
									</span>
									{#if progress}
										<span>
											<StatusBadge
												label={t(stageLabel[progress.stage])}
												tone={stageTone(progress)}
											/>
										</span>
										<span
											class="h-1 overflow-hidden rounded-full bg-surface-hover"
											role={fraction === null ? undefined : 'img'}
											aria-label={fraction === null
												? undefined
												: t('overview.running.progress', {
														percent: formatPercent(fraction, i18n.locale)
													})}
										>
											{#if fraction !== null}
												<span
													class="block h-full bg-info"
													style:width={`${Math.round(fraction * 100)}%`}
												></span>
											{/if}
										</span>
										<span
											class="text-right text-[0.84375rem] font-semibold tabular-nums"
											aria-hidden="true"
										>
											{fraction === null ? '' : formatPercent(fraction, i18n.locale)}
										</span>
									{/if}
								</a>
							</li>
						{/each}
					</ul>
				{/if}
			</section>
		</div>

		<div
			class="grid min-w-0 grid-cols-[minmax(0,1fr)] items-start gap-4 sm:grid-cols-2 xl:grid-cols-1"
		>
			{#if overview.storage}
				{@const storage = overview.storage}
				{@const used = storage.total_bytes > 0 ? storage.used_bytes / storage.total_bytes : 0}
				{@const audiobooks =
					storage.total_bytes > 0
						? Math.min(used, storage.audiobook_bytes / storage.total_bytes)
						: 0}
				<section class={[card, 'px-4.5 pt-3.5 pb-4']}>
					<h2 class={cardTitle}>{t('overview.storage')}</h2>
					<p class="mt-2 flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
						<span class="text-[1.875rem] leading-[1.1] font-extrabold tracking-tight">
							{formatBytes(storage.used_bytes, i18n.locale)}
						</span>
						<span class="text-fg-muted">
							{t('overview.storage.used', { total: formatBytes(storage.total_bytes, i18n.locale) })}
						</span>
					</p>
					<div
						class="mt-3 flex h-1.5 gap-0.5 overflow-hidden rounded-full bg-surface-hover"
						role="img"
						aria-label={t('overview.storage.percent', {
							percent: formatPercent(used, i18n.locale)
						})}
					>
						<!-- The audiobooks first, then everything else on the disk. -->
						{#if audiobooks > 0}
							<div class="h-full min-w-1 bg-fg" style:width={`${audiobooks * 100}%`}></div>
						{/if}
						<div class="h-full bg-fg-faint/60" style:width={`${(used - audiobooks) * 100}%`}></div>
					</div>
					<p class="mt-2.5 flex flex-wrap items-baseline gap-x-2 text-sm">
						<span class="flex items-center gap-1.5 font-medium">
							<span class="size-2 shrink-0 rounded-full bg-fg" aria-hidden="true"></span>
							{t('overview.storage.audiobooks')}
						</span>
						<span class="ml-auto tabular-nums">
							{formatBytes(storage.audiobook_bytes, i18n.locale)}
							<span class="text-fg-muted">
								· {t('overview.storage.share', { percent: formatShare(audiobooks, i18n.locale) })}
							</span>
						</span>
					</p>
					<p class="mt-2.5 flex justify-between gap-3 text-[0.8125rem] text-fg-muted">
						<span class="min-w-0 truncate" title={storage.path}>{storage.path}</span>
						<span class="shrink-0 tabular-nums">
							{t('overview.storage.free', { free: formatBytes(storage.free_bytes, i18n.locale) })}
						</span>
					</p>
				</section>
			{/if}

			{#if overview.added.length > 0}
				{@const latest = overview.added[0]}
				<section class={[card, 'px-4.5 pt-3.5 pb-4']}>
					<div class="flex items-baseline gap-2">
						<h2 class={[cardTitle, 'flex-1']}>{t('overview.added')}</h2>
						<a href={resolve('/library?view=books&sort=added')} class={quietLink}
							>{t('overview.added.more')}</a
						>
					</div>
					<ul class="mt-3 grid grid-cols-3 gap-2.5">
						{#each overview.added as book (book.book_id)}
							<li class="min-w-0">
								<a
									href={resolve(`/library?view=books&${new URLSearchParams({ q: book.title })}`)}
									title={book.title}
									class="block"
								>
									{#if book.cover_url}
										<img
											src={book.cover_url}
											alt={book.title}
											loading="lazy"
											referrerpolicy="no-referrer"
											class="aspect-square w-full rounded-sm object-cover"
										/>
									{:else}
										<span
											class="grid aspect-square w-full place-items-center rounded-sm bg-surface-sunken text-fg-muted"
										>
											<BookAudio class="size-1/3" aria-hidden="true" />
											<span class="sr-only">{book.title}</span>
										</span>
									{/if}
								</a>
							</li>
						{/each}
					</ul>
					<p class="mt-2.5 truncate text-[0.8125rem] text-fg-muted">
						{t('overview.added.latest', {
							title: latest.title,
							when: formatRelative(latest.added_at, i18n.locale)
						})}
					</p>
				</section>
			{/if}
		</div>
	</div>
{/if}
