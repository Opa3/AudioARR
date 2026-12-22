<script lang="ts">
	import { resolve } from '$app/paths';
	import {
		ignoreItem,
		matchItem,
		retryItem,
		type ListCandidate,
		type ListItem
	} from '#lib/api/lists.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import LanguageBadge from '#lib/components/LanguageBadge.svelte';
	import { durationParts, formatDate } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import StateWord from '#lib/portal/StateWord.svelte';
	import Cover from '#lib/wishes/Cover.svelte';
	import StatusBadge from '#lib/wishes/StatusBadge.svelte';
	import { ExternalLink } from '@lucide/svelte';
	import { DONE_STATES, RETRY_STATES, itemStateDot, itemStateTone, stateLabel } from './labels';

	/**
	 * One entry of a list (UP-20): what it became, and for unclear ones the hits at Audible to
	 * pick from. `admin`: links into the admin area.
	 */
	let {
		item,
		listId,
		admin,
		onchange
	}: {
		item: ListItem;
		listId: number;
		admin: boolean;
		onchange: (item: ListItem) => void;
	} = $props();

	let busy = $state(false);
	let problem = $state<string | null>(null);
	let byHand = $state(false);
	let asin = $state('');

	const done = $derived(DONE_STATES.has(item.state));
	const canRetry = $derived(RETRY_STATES.has(item.state));
	const canIgnore = $derived(!done && item.state !== 'ignored');
	const showCandidates = $derived(!done && item.candidates.length > 0);
	// Small print under the entry: since when on the list, which edition, gone from the list.
	const meta = $derived.by(() => {
		const parts: string[] = [];
		if (item.added_at) {
			parts.push(t('lists.items.added', { date: formatDate(item.added_at, i18n.locale) }));
		}
		if (item.edition_asin) {
			const how = item.matched_by ? ` (${t(`lists.matched.${item.matched_by}`)})` : '';
			parts.push(`ASIN ${item.edition_asin}${how}`);
		}
		if (item.removed) parts.push(t('lists.items.gone'));
		return parts;
	});
	const asinValid = $derived(/^[A-Z0-9]{10}$/i.test(asin.trim()));

	async function act(run: () => Promise<ListItem>): Promise<void> {
		busy = true;
		problem = null;
		try {
			onchange(await run());
			byHand = false;
			asin = '';
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	function seriesText(series: { name: string; position: string | null }): string {
		return series.position ? `${series.name} ${series.position}` : series.name;
	}

	function runtime(candidate: ListCandidate): string | null {
		if (!candidate.runtime_minutes) return null;
		return durationParts(candidate.runtime_minutes * 60)
			.map((part) => t(part.key, { count: part.count }))
			.join(' ');
	}
</script>

<li class="grid gap-2 px-4 py-3">
	<div class="flex gap-3">
		<Cover url={item.cover_url} size="sm" />
		<div class="grid min-w-0 flex-1 gap-1">
			<div class="flex flex-wrap items-center gap-x-3 gap-y-1">
				<p class="min-w-0 font-medium break-words">
					{#if item.url}
						<a
							href={item.url}
							target="_blank"
							rel="external noreferrer"
							class="hover:underline"
							title={t('lists.items.atSource')}
						>
							{item.title}
							<ExternalLink class="inline size-3.5 text-fg-muted" aria-hidden="true" />
						</a>
					{:else}
						{item.title}
					{/if}
				</p>
				{#if admin}
					<StatusBadge label={t(stateLabel(item.state))} tone={itemStateTone[item.state]} />
				{:else}
					<!-- The request app says a state as a word with a dot in its colours, no box. -->
					<StateWord word={t(stateLabel(item.state, 'app'))} dot={itemStateDot[item.state]} />
				{/if}
			</div>
			{#if item.authors.length > 0}
				<p class="text-sm text-fg-muted">{item.authors.join(', ')}</p>
			{/if}
			{#if item.detail}
				<p class="text-sm">{item.detail}</p>
			{/if}
			{#if meta.length > 0 || item.wish_id}
				<p class="text-xs text-fg-muted">
					{meta.join(' · ')}{#if item.wish_id}
						{meta.length > 0 ? ' · ' : ''}<a
							href={admin
								? resolve('/wishes/[id]', { id: String(item.wish_id) })
								: resolve('/app/requests/[id]', { id: String(item.wish_id) })}
							class="link">{t('lists.items.wish')}</a
						>{/if}
				</p>
			{/if}
		</div>
	</div>

	{#if showCandidates}
		<div class="grid gap-2 sm:pl-13">
			<p class="text-xs font-medium text-fg-muted">{t('lists.items.candidates')}</p>
			<ul class="grid gap-2">
				{#each item.candidates as candidate (candidate.asin)}
					<li class="flex gap-3 rounded-md border border-border p-2">
						<Cover url={candidate.cover_url} size="sm" />
						<div class="grid min-w-0 flex-1 gap-0.5 text-sm">
							<p class="font-medium break-words">
								{candidate.title}{#if candidate.subtitle}<span class="font-normal text-fg-muted">
										· {candidate.subtitle}</span
									>{/if}
							</p>
							{#if candidate.authors.length > 0}
								<p class="text-fg-muted">{candidate.authors.join(', ')}</p>
							{/if}
							<p class="flex flex-wrap items-center gap-x-2 text-xs text-fg-muted">
								<LanguageBadge
									language={candidate.language === 'de' || candidate.language === 'en'
										? candidate.language
										: null}
								/>
								{#if candidate.narrators.length > 0}
									<span>{t('edition.narratedBy', { names: candidate.narrators.join(', ') })}</span>
								{/if}
								{#if runtime(candidate)}<span>· {runtime(candidate)}</span>{/if}
								{#if candidate.abridged}<span>· {t('lists.items.abridged')}</span>{/if}
								{#if candidate.series[0]}
									<span>· {seriesText(candidate.series[0])}</span>
								{/if}
								<span>· {candidate.asin}</span>
							</p>
						</div>
						<button
							type="button"
							disabled={busy}
							onclick={() => act(() => matchItem(listId, item.id, candidate.asin))}
							class="self-center rounded-md bg-accent px-3 py-1.5 text-sm font-medium whitespace-nowrap text-accent-fg disabled:opacity-50"
						>
							{t('lists.items.match')}
						</button>
					</li>
				{/each}
			</ul>
		</div>
	{/if}

	{#if !done}
		<div class="flex flex-wrap items-center gap-2 sm:pl-13">
			{#if byHand}
				<form
					class="flex flex-wrap items-center gap-2"
					onsubmit={(event) => {
						event.preventDefault();
						if (asinValid) void act(() => matchItem(listId, item.id, asin.trim().toUpperCase()));
					}}
				>
					<label class="sr-only" for={`asin-${item.id}`}>{t('lists.items.byHandHelp')}</label>
					<input
						id={`asin-${item.id}`}
						bind:value={asin}
						placeholder="B0…"
						title={t('lists.items.byHandHelp')}
						maxlength="10"
						class="w-36 rounded-md border border-border bg-surface px-3 py-1 text-sm uppercase"
					/>
					<button
						type="submit"
						disabled={busy || !asinValid}
						class="rounded-md bg-accent px-3 py-1 text-sm font-medium text-accent-fg disabled:opacity-50"
					>
						{t('lists.items.match')}
					</button>
				</form>
			{:else}
				<button
					type="button"
					onclick={() => (byHand = true)}
					class="rounded-md border border-border px-3 py-1 text-sm hover:bg-surface-sunken"
				>
					{t('lists.items.byHand')}
				</button>
			{/if}
			{#if canRetry}
				<button
					type="button"
					disabled={busy}
					onclick={() => act(() => retryItem(listId, item.id))}
					class="rounded-md border border-border px-3 py-1 text-sm hover:bg-surface-sunken disabled:opacity-50"
				>
					{t('lists.items.retry')}
				</button>
			{/if}
			{#if canIgnore}
				<button
					type="button"
					disabled={busy}
					onclick={() => act(() => ignoreItem(listId, item.id))}
					class="rounded-md border border-border px-3 py-1 text-sm text-fg-muted hover:bg-surface-sunken disabled:opacity-50"
				>
					{t('lists.items.ignore')}
				</button>
			{/if}
		</div>
	{/if}
	{#if problem}
		<p class="text-sm text-danger sm:pl-13" role="alert">{problem}</p>
	{/if}
</li>
