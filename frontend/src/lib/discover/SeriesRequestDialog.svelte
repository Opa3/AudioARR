<script lang="ts">
	import { getSeriesPreview, type Language, type SeriesPreview } from '#lib/api/catalog.ts';
	import { requestSeries } from '#lib/api/discover.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import type { Wish } from '#lib/api/wishes.ts';
	import { me as myself, refreshMe } from '#lib/app/me.svelte.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { quotaSentence } from '#lib/portal/quota.ts';
	import { portalState, wishAsks } from '#lib/portal/state.ts';
	import StateWord from '#lib/portal/StateWord.svelte';
	import { reloadWatching, toggleFollow, watching } from '#lib/watchlist/watching.svelte.ts';
	import { BellRing, X } from '@lucide/svelte';
	import { seriesHref } from './links.ts';
	import { roomFor, seriesCounts } from './seriesRequest.ts';

	/**
	 * "Ganze Serie anfragen" from the page of one book: what the series holds, what is missing,
	 * and one press that asks for every missing volume and, unless unticked, follows the series,
	 * so that volumes that come out later are requested by themselves (AP-182). Choosing single
	 * volumes stays on the page of the series. The request is undoable: the book shows the toast
	 * "Angefragt" with "Rückgängig" once the dialog closed (`onrequested`). Flat, and in the
	 * words of the request app: no red, the room left as one sentence (`Me.quota`).
	 */
	let {
		series,
		language,
		onrequested
	}: {
		/** The series of the book that Audible knows, its main one first. */
		series: { asin: string; name: string }[];
		language: Language | null;
		/** After the request, once the dialog closed: the request and the name of the series. */
		onrequested: (wish: Wish, name: string) => void;
	} = $props();

	let dialog = $state<HTMLDialogElement | null>(null);
	let chosen = $state<string | null>(null);
	let preview = $state<SeriesPreview | null>(null);
	let loadProblem = $state<string | null>(null);
	let follow = $state(true);
	let busy = $state(false);
	let problem = $state<string | null>(null);
	const me = $derived(myself.current);

	export function show(): void {
		chosen = series[0]?.asin ?? null;
		follow = true;
		problem = null;
		dialog?.showModal();
		void load();
		void refreshMe();
	}

	function close(): void {
		dialog?.close();
	}

	async function load(): Promise<void> {
		const wanted = chosen;
		preview = null;
		loadProblem = null;
		problem = null;
		if (!wanted) return;
		try {
			const found = await getSeriesPreview(wanted, language);
			if (wanted === chosen) preview = found;
		} catch (cause) {
			if (wanted === chosen) loadProblem = problemOf(cause).message ?? t('error.network');
		}
	}

	const name = $derived(
		preview?.name ?? series.find((one) => one.asin === chosen)?.name ?? series[0]?.name ?? ''
	);
	const counts = $derived(preview ? seriesCounts(preview) : null);
	const missing = $derived(counts?.missing ?? 0);
	const followed = $derived(chosen !== null && watching.series[chosen] !== undefined);
	/** There is something to ask for. Else the dialog can only offer to follow. */
	const canRequest = $derived(preview !== null && preview.wish === null && missing > 0);
	const mayFollow = $derived(watching.canFollow && !followed);
	const room = $derived(roomFor(me));
	// A series is never requested in part: more missing volumes than the limits allow is a no.
	const tooMany = $derived(canRequest && room !== null && missing > room);
	/** How many more audiobooks the limits leave, as the profile says it. */
	const quota = $derived(quotaSentence(me?.quota, t, i18n.locale));

	async function submit(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		if (!preview) return;
		busy = true;
		problem = null;
		try {
			if (canRequest) {
				const withFollow = mayFollow && follow;
				const wish = await requestSeries(preview.asin, [], withFollow, true);
				// The request is made: a list of followed series that did not load must not undo it.
				if (withFollow) await reloadWatching().catch(() => undefined);
				close();
				onrequested(wish, name);
			} else if (mayFollow) {
				await toggleFollow(preview.asin);
				close();
			}
		} catch (cause) {
			const found = problemOf(cause);
			if (found.limitReached) {
				// Say how much room is left, with the newest numbers.
				await refreshMe();
				problem = quota ?? found.message;
			} else {
				problem = found.message ?? t('error.network');
			}
		} finally {
			busy = false;
		}
	}
</script>

<dialog
	bind:this={dialog}
	aria-labelledby="series-request-title"
	class="m-auto w-[min(34rem,calc(100vw-2rem))] rounded-lg border border-border bg-surface-raised p-0 text-fg backdrop:bg-scrim"
>
	<form onsubmit={submit} class="grid max-h-[85vh] grid-rows-[auto_1fr_auto]">
		<header class="flex items-start justify-between gap-3 border-b border-border px-4 py-3">
			<h2 id="series-request-title" class="text-lg font-semibold">
				{t('discover.seriesRequest.title', { name })}
			</h2>
			<button
				type="button"
				onclick={close}
				class="rounded-md p-1 text-fg-muted hover:bg-surface-sunken hover:text-fg"
				aria-label={t('discover.seriesRequest.close')}
			>
				<X class="size-5" aria-hidden="true" />
			</button>
		</header>

		<div class="grid content-start gap-4 overflow-y-auto px-4 py-4">
			{#if series.length > 1}
				<fieldset class="grid gap-2">
					<legend class="mb-1 text-sm font-medium">{t('discover.seriesRequest.which')}</legend>
					{#each series as one (one.asin)}
						<label
							class={[
								'flex cursor-pointer items-center gap-3 rounded-md border px-3 py-2 text-sm font-medium',
								chosen === one.asin ? 'border-accent bg-accent-soft' : 'border-border'
							]}
						>
							<input
								type="radio"
								name="series"
								value={one.asin}
								bind:group={chosen}
								onchange={load}
								class="accent-accent"
							/>
							<span class="min-w-0 truncate">{one.name}</span>
						</label>
					{/each}
				</fieldset>
			{/if}

			{#if loadProblem}
				<div class="grid justify-items-start gap-2" role="alert">
					<p class="text-sm">{loadProblem}</p>
					<button type="button" onclick={load} class="text-sm link">{t('common.retry')}</button>
				</div>
			{:else if !preview || !counts}
				<p class="text-sm text-fg-muted" aria-live="polite">{t('common.loading')}</p>
			{:else}
				<dl
					class={[
						'grid divide-x divide-border rounded-md border border-border text-center',
						counts.requested > 0 ? 'grid-cols-4' : 'grid-cols-3'
					]}
				>
					{@render count(t('discover.seriesRequest.volumes'), counts.volumes)}
					{@render count(t('discover.seriesRequest.owned'), counts.owned)}
					{#if counts.requested > 0}
						{@render count(t('discover.seriesRequest.requested'), counts.requested)}
					{/if}
					{@render count(t('discover.seriesRequest.missing'), counts.missing, true)}
				</dl>

				{#if preview.wish}
					{@const standing = portalState(
						{ status: preview.wish.status, asksYou: wishAsks(preview.wish) },
						i18n.locale
					)}
					<p class="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
						{t('discover.seriesRequest.already')}
						{#if standing}<StateWord {standing} />{/if}
					</p>
				{:else if missing === 0}
					<p class="text-sm text-fg-muted">{t('discover.series.nothingMissing')}</p>
				{/if}

				{#if followed}
					<p class="flex items-start gap-2 text-sm">
						<BellRing class="mt-0.5 size-4 shrink-0 text-accent" aria-hidden="true" />
						<span>{t('watchlist.followingHelp')}</span>
					</p>
				{:else if mayFollow && canRequest}
					<label class="flex items-start gap-2 text-sm">
						<input type="checkbox" bind:checked={follow} class="mt-0.5 size-4 accent-accent" />
						<span class="grid gap-0.5">
							<span class="font-medium">{t('watchlist.followWith')}</span>
							<span class="text-fg-muted">{t('watchlist.followWithHelp')}</span>
						</span>
					</label>
				{:else if mayFollow}
					<p class="text-sm text-fg-muted">{t('watchlist.followOffer')}</p>
				{/if}

				{#if canRequest && (me?.requires_approval || quota)}
					<div class="grid gap-1 rounded-md bg-surface-sunken px-3 py-2 text-sm text-fg-muted">
						{#if me?.requires_approval}<p>{t('discover.dialog.approval')}</p>{/if}
						{#if quota}<p>{quota}</p>{/if}
						{#if tooMany}
							<p class="font-semibold text-fg">{t('discover.seriesRequest.tooMany')}</p>
						{/if}
					</div>
				{/if}
			{/if}

			{#if problem}
				<p class="text-sm font-semibold" role="alert">{problem}</p>
			{/if}
		</div>

		<footer
			class="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-t border-border px-4 py-3"
		>
			{#if chosen}
				<a href={seriesHref(chosen, language)} class="text-sm link">
					{t(canRequest ? 'discover.seriesRequest.choose' : 'discover.seriesRequest.toSeries')}
				</a>
			{/if}
			<div class="ml-auto flex gap-2">
				<button
					type="button"
					onclick={close}
					class="rounded-md px-3 py-1.5 text-sm text-fg-muted hover:bg-surface-sunken hover:text-fg"
				>
					{t(
						canRequest || (preview && mayFollow)
							? 'discover.dialog.cancel'
							: 'discover.seriesRequest.close'
					)}
				</button>
				{#if canRequest}
					<button
						type="submit"
						disabled={busy || tooMany}
						class="rounded-md bg-accent px-4 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50"
					>
						{t('discover.seriesRequest.submit', { count: missing })}
					</button>
				{:else if preview && mayFollow}
					<button
						type="submit"
						disabled={busy}
						class="rounded-md bg-accent px-4 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50"
					>
						{t('watchlist.follow')}
					</button>
				{/if}
			</div>
		</footer>
	</form>
</dialog>

{#snippet count(label: string, value: number, strong = false)}
	<div class="flex flex-col-reverse px-2 py-2.5">
		<dt class="text-xs text-fg-muted">{label}</dt>
		<dd
			class={['text-xl leading-tight font-bold tabular-nums', strong && value > 0 && 'text-accent']}
		>
			{value}
		</dd>
	</div>
{/snippet}
