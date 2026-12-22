<script lang="ts">
	import { resolve } from '$app/paths';
	import { problemOf } from '#lib/api/problems.ts';
	import { wishTitle, type Wish, type WishAction } from '#lib/api/wishes.ts';
	import LanguageBadge from '#lib/components/LanguageBadge.svelte';
	import MoreMenu from '#lib/components/MoreMenu.svelte';
	import { formatPercent, formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { MessageCircleQuestionMark } from '@lucide/svelte';
	import { actionHref, performAction } from './act';
	import AskPanel from './AskPanel.svelte';
	import Cover from './Cover.svelte';
	import FallbackNote from './FallbackNote.svelte';
	import QuestionLine from './QuestionLine.svelte';
	import StatusBadge from './StatusBadge.svelte';
	import WishOptions from './WishOptions.svelte';
	import { actionLabel, wishStatusLabel, wishStatusTone } from './labels';
	import { selectable as markable } from './bulk';
	import { personTone } from './person';
	import { barFraction, etaText, hintText, volumeSummary } from './progress';

	/**
	 * A wish in the list of the admin area (docs/oberflaeche.md): a table row on wide screens
	 * (`layout: 'row'`), a stacked entry on narrow ones (`'card'`). The button in the row is
	 * what the wish needs from a person; everything else it offers stands behind "more".
	 */
	let {
		wish,
		layout,
		pick = false,
		created = true,
		selected = false,
		onselect,
		onchange
	}: {
		wish: Wish;
		layout: 'row' | 'card';
		/** The list has a column for choosing several wishes that wait for approval. */
		pick?: boolean;
		/** Rows: the list has the column "created". */
		created?: boolean;
		selected?: boolean;
		onselect?: (selected: boolean) => void;
		/** The wish after a change. */
		onchange: (wish: Wish) => void;
	} = $props();

	const card = $derived(layout === 'card');
	const title = $derived(wishTitle(wish));
	const href = $derived(resolve('/wishes/[id]', { id: String(wish.id) }));
	const cover = $derived(
		wish.book?.cover_url ?? wish.volumes.find((volume) => volume.book?.cover_url)?.book?.cover_url
	);
	const primarySeries = $derived(wish.book?.series.find((series) => series.is_primary));
	const byline = $derived(
		[
			wish.book?.authors.map((author) => author.name).join(', '),
			primarySeries
				? primarySeries.position
					? t('edition.seriesVolume', {
							series: primarySeries.name,
							position: primarySeries.position
						})
					: primarySeries.name
				: null,
			wish.series ? t('wish.volumes', { count: wish.volumes.length }) : null,
			wish.edition_id !== null ? t('wish.pinned') : null
		].filter(Boolean)
	);

	const progress = $derived(wish.progress ?? null);
	const fraction = $derived(progress ? barFraction(progress) : null);
	/** Under the bar: the volumes of a series, why it waits, or how long it still takes. */
	const progressNote = $derived.by(() => {
		if (!progress) return null;
		if (progress.volumes) return volumeSummary(progress.volumes, t);
		// Two hints speak to the person who wished; here the badge and the button say the same.
		if (progress.hint !== 'admin_checking' && progress.hint !== 'failed') {
			const hint = hintText(progress, t, i18n.locale);
			if (hint) return hint;
		}
		return progress.eta_seconds !== null ? etaText(progress.eta_seconds, t) : null;
	});

	const offers = (action: WishAction): boolean => wish.actions.includes(action);
	const waits = $derived(offers('approve'));
	/** Where a person decides: the decision on the page of the wish, or the page itself. */
	const decideHref = $derived.by(() => {
		if (waits) return null;
		if (wish.status !== 'needs_attention' && !offers('accept_fallback')) return null;
		if (wish.status === 'needs_attention' && offers('decide')) return actionHref(wish, 'decide');
		return href;
	});
	const retries = $derived(!waits && !decideHref && wish.status === 'failed' && offers('retry'));
	const further = $derived(
		wish.actions.filter(
			(action) => action !== 'approve' && action !== 'reject' && !(retries && action === 'retry')
		)
	);

	let busy = $state(false);
	let problem = $state<string | null>(null);
	let rejecting = $state(false);
	let confirmCancel = $state(false);

	async function run(action: WishAction): Promise<void> {
		busy = true;
		problem = null;
		try {
			onchange(await performAction(wish, action));
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
			confirmCancel = false;
		}
	}

	const small = $derived(
		card
			? 'inline-flex h-9 items-center rounded-md border border-border-strong px-3.5 text-sm font-bold hover:bg-surface-hover disabled:opacity-50'
			: 'inline-flex h-7.5 items-center rounded-[5px] border border-border-strong px-3 text-[0.8125rem] font-bold whitespace-nowrap hover:bg-surface-hover disabled:opacity-50'
	);
	const icon = $derived(
		card
			? 'grid size-9 place-items-center rounded-md border border-border-strong text-fg-muted hover:bg-surface-hover hover:text-fg disabled:opacity-50'
			: 'grid size-7.5 place-items-center rounded-[5px] border border-border-strong text-fg-muted hover:bg-surface-hover hover:text-fg disabled:opacity-50'
	);
	const entry =
		'flex min-h-9 w-full items-center rounded-md px-2.5 py-1.5 text-left text-sm font-semibold text-fg-muted hover:bg-surface-hover hover:text-fg disabled:opacity-50';
	const cell = 'px-[0.4375rem] py-2 align-middle';
</script>

{#snippet check()}
	{#if onselect && markable(wish)}
		<input
			type="checkbox"
			checked={selected}
			onchange={(event) => onselect(event.currentTarget.checked)}
			aria-label={t('wishes.select', { title })}
			class="block size-5"
		/>
	{/if}
{/snippet}

{#snippet name()}
	<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -- resolved above -->
	<a {href} class={['font-semibold hover:underline', card ? 'line-clamp-2' : 'block truncate']}>
		{#if wish.series}<span class="text-fg-muted">{t('wish.seriesPrefix')}</span>{/if}
		{#if wish.replaces}<span class="text-fg-muted">{t('upgrade.prefix')}</span>{/if}
		{title}
	</a>
	<div class="mt-px flex items-center gap-1.5 text-[0.8125rem] text-fg-muted">
		<LanguageBadge language={wish.language} />
		<span class="min-w-0 truncate">{byline.join(' · ')}</span>
	</div>
	{#if wish.status_message}
		<p
			class={['mt-0.5 text-[0.8125rem]', card ? 'line-clamp-3' : 'line-clamp-2']}
			title={card ? undefined : wish.status_message}
		>
			{wish.status_message}
		</p>
	{/if}
	<FallbackNote {wish} />
	<WishOptions {wish} compact />
	<QuestionLine {wish} />
{/snippet}

{#snippet by()}
	{#if wish.requested_by}
		<span class="flex min-w-0 items-center gap-2 text-sm">
			<span
				class={[
					'grid size-5.5 shrink-0 place-items-center rounded-full text-[0.6875rem] font-bold text-avatar-fg uppercase',
					personTone(wish.requested_by)
				]}
				aria-hidden="true"
			>
				{wish.requested_by.charAt(0)}
			</span>
			<span class="min-w-0 truncate">{wish.requested_by}</span>
		</span>
	{/if}
{/snippet}

{#snippet standing()}
	<StatusBadge label={t(wishStatusLabel[wish.status])} tone={wishStatusTone[wish.status]} />
{/snippet}

{#snippet note()}
	{#if progressNote}
		<p
			class={['text-[0.8125rem] text-fg-muted', !card && 'line-clamp-2']}
			title={card ? undefined : progressNote}
		>
			{progressNote}
		</p>
	{/if}
{/snippet}

{#snippet bar()}
	{#if fraction !== null}
		<div class="flex items-center gap-2.5">
			<div
				class="h-1 min-w-0 flex-1 overflow-hidden rounded-full bg-surface-hover"
				role="progressbar"
				aria-label={t('wishes.col.progress')}
				aria-valuemin="0"
				aria-valuemax="100"
				aria-valuenow={Math.round(fraction * 100)}
			>
				<div class="h-full bg-info" style:width={`${Math.round(fraction * 100)}%`}></div>
			</div>
			<span
				class="w-10 shrink-0 text-right text-[0.84375rem] font-semibold tabular-nums"
				aria-hidden="true"
			>
				{formatPercent(fraction, i18n.locale)}
			</span>
		</div>
	{/if}
{/snippet}

{#snippet actions()}
	<div class="flex items-center justify-end gap-1.5">
		{#if waits}
			<button type="button" onclick={() => run('approve')} disabled={busy} class={small}>
				{t('wish.action.approve')}
			</button>
			{#if offers('reject')}
				<button
					type="button"
					onclick={() => (rejecting = !rejecting)}
					disabled={busy}
					aria-expanded={rejecting}
					aria-label={t('questions.admin.askOne', { title })}
					title={t('questions.admin.ask')}
					class={icon}
				>
					<MessageCircleQuestionMark
						class="size-[0.9375rem]"
						strokeWidth={2.2}
						aria-hidden="true"
					/>
				</button>
			{/if}
		{:else if decideHref}
			<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -- resolved above -->
			<a href={decideHref} class={small}>{t('wishes.decide')}</a>
		{:else if retries}
			<button type="button" onclick={() => run('retry')} disabled={busy} class={small}>
				{t('wish.action.retry')}
			</button>
		{/if}
		<MoreMenu label={t('wishes.moreActions', { title })} roomy={card}>
			{#snippet children(close)}
				<!-- eslint-disable svelte/no-navigation-without-resolve -- resolved above and in act.ts -->
				<a {href} class={entry}>{t('wishes.open')}</a>
				{#each further as action (action)}
					{@const target = actionHref(wish, action)}
					{#if target}
						<a href={target} class={entry}>{t(actionLabel[action])}</a>
					{:else if action === 'cancel'}
						<button
							type="button"
							disabled={busy}
							onclick={async () => {
								if (!confirmCancel) {
									confirmCancel = true;
									return;
								}
								await run('cancel');
								close();
							}}
							class={[entry, confirmCancel && 'text-danger hover:text-danger']}
						>
							{confirmCancel
								? t(wish.series ? 'wish.action.cancelSeriesConfirm' : 'wish.action.cancelConfirm')
								: t('wish.action.cancel')}
						</button>
					{:else}
						<button
							type="button"
							disabled={busy}
							onclick={async () => {
								await run(action);
								close();
							}}
							class={entry}
						>
							{t(actionLabel[action])}
						</button>
					{/if}
				{/each}
				{#if progress?.library_url}
					<a href={progress.library_url} target="_blank" rel="noopener noreferrer" class={entry}>
						{t('request.openInLibrary')}
					</a>
				{/if}
				<!-- eslint-enable svelte/no-navigation-without-resolve -->
			{/snippet}
		</MoreMenu>
	</div>
{/snippet}

{#snippet more()}
	{#if rejecting}
		<AskPanel {wish} {onchange} onclose={() => (rejecting = false)} {card} />
	{/if}
	{#if problem}
		<p class="text-sm text-danger" role="alert">{problem}</p>
	{/if}
{/snippet}

{#if card}
	<li
		class={[
			'grid grid-cols-1 gap-2.5 border-t border-border px-3.5 py-3 first:border-t-0',
			selected && 'bg-surface-raised'
		]}
	>
		<div class="flex items-start gap-3">
			<Cover url={cover ?? null} size="sm" />
			<div class="min-w-0 flex-1">{@render name()}</div>
			{@render check()}
		</div>
		<div class="grid gap-1.5">
			<div class="flex items-center gap-3">
				{@render standing()}
				{#if fraction !== null}
					<div class="min-w-0 flex-1">{@render bar()}</div>
				{/if}
			</div>
			{@render note()}
		</div>
		<div class="flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
			<div class="flex min-w-0 items-center gap-2 text-fg-muted">
				{@render by()}
				<span class="text-[0.8125rem] whitespace-nowrap">
					{formatRelative(wish.created_at, i18n.locale)}
				</span>
			</div>
			<div class="ml-auto">{@render actions()}</div>
		</div>
		{#if rejecting || problem}
			<div class="grid gap-2">{@render more()}</div>
		{/if}
	</li>
{:else}
	<tr class={['border-t border-border', selected && 'bg-surface-raised']}>
		{#if pick}
			<td class={[cell, 'pl-3.5']}>{@render check()}</td>
		{/if}
		<td class={[cell, !pick && 'pl-3.5']}><Cover url={cover ?? null} size="sm" /></td>
		<td class={cell}>{@render name()}</td>
		<td class={cell}>{@render by()}</td>
		<td class={cell}>{@render standing()}</td>
		<td class={cell}>
			{@render bar()}
			{@render note()}
		</td>
		{#if created}
			<td class={[cell, 'text-[0.8125rem] whitespace-nowrap text-fg-muted']}>
				{formatRelative(wish.created_at, i18n.locale)}
			</td>
		{/if}
		<td class={[cell, 'pr-3.5']}>{@render actions()}</td>
	</tr>
	{#if rejecting || problem}
		<tr class={[selected && 'bg-surface-raised']}>
			<td colspan={5 + (pick ? 1 : 0) + (created ? 1 : 0) + 1} class="px-3.5 pb-3">
				<div class="grid gap-2">{@render more()}</div>
			</td>
		</tr>
	{/if}
{/if}
