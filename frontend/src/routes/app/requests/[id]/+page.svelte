<script lang="ts">
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { problemOf } from '#lib/api/problems.ts';
	import { getWish, wishTitle, type Wish } from '#lib/api/wishes.ts';
	import RequestRow from '#lib/app/RequestRow.svelte';
	import { concerns, ownActions, requestBookAsin } from '#lib/app/requests.ts';
	import WithdrawButton from '#lib/app/WithdrawButton.svelte';
	import { viewHeading } from '#lib/book/open.svelte.ts';
	import LanguageBadge from '#lib/components/LanguageBadge.svelte';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { bookHref } from '#lib/discover/links.ts';
	import { formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { reloadOnLive } from '#lib/live.ts';
	import ListenButton from '#lib/portal/ListenButton.svelte';
	import { portalState, requestHint, stateWord, volumeWords, wishAsks } from '#lib/portal/state.ts';
	import StateWord from '#lib/portal/StateWord.svelte';
	import StepWords from '#lib/portal/StepWords.svelte';
	import ReportProblem from '#lib/reports/ReportProblem.svelte';
	import Cover from '#lib/wishes/Cover.svelte';
	import NotifyMe from '#lib/wishes/NotifyMe.svelte';
	import WishOptions from '#lib/wishes/WishOptions.svelte';
	import { busyStatuses } from '#lib/wishes/labels.ts';
	import { barFraction, etaText } from '#lib/wishes/progress.ts';
	import { ArrowLeft } from '@lucide/svelte';

	// One own request in the request app (AP-190). A request for a book is shown by its book
	// (portal "Buch als Bühne"), which follows it live: links from messages and older pages land
	// here and go on to the book. This page stays for a whole series and for a book without an
	// ASIN: where it stands in one word and the four steps, the way to the book in Audiobookshelf
	// once it is ready, "notify me", "report a problem" and withdrawing. One that cannot be done
	// says why. The API answers 404 for requests of other people.
	const id = $derived(Number(page.params.id));

	let wish = $state<Wish | null>(null);
	let loadProblem = $state<string | null>(null);

	async function load(): Promise<void> {
		try {
			wish = await getWish(id);
			loadProblem = null;
		} catch (cause) {
			loadProblem = problemOf(cause).message ?? t('error.network');
		}
	}

	$effect(() => {
		void id;
		wish = null;
		void load();
	});

	/** The edition whose book shows this request; it takes this page's place in the history. */
	const bookAsin = $derived(wish ? requestBookAsin(wish) : null);
	$effect(() => {
		if (bookAsin) void goto(bookHref(bookAsin), { replace: true });
	});

	// Downloads report their progress without events: look again while something runs.
	const working = $derived(
		wish !== null &&
			bookAsin === null &&
			(busyStatuses.includes(wish.status) ||
				wish.volumes.some((volume) => busyStatuses.includes(volume.status)))
	);
	$effect(() => {
		if (!working) return;
		const timer = setInterval(load, 10_000);
		return () => clearInterval(timer);
	});

	$effect(() =>
		reloadOnLive(load, {
			filter: (event) => event.wish_id === id || (wish !== null && concerns(wish, event))
		})
	);

	function changed(updated: Wish): void {
		if (wish && updated.id === wish.id) wish = updated;
		void load();
	}

	const book = $derived(wish?.book ?? null);
	const primarySeries = $derived(book?.series.find((series) => series.is_primary) ?? null);
	const progress = $derived(wish?.progress ?? null);
	const standing = $derived(
		wish
			? portalState({ status: wish.status, progress, asksYou: wishAsks(wish) }, i18n.locale)
			: null
	);
	const fraction = $derived(progress ? barFraction(progress) : null);
	const details = $derived(
		progress
			? [
					progress.percent !== null ? t('request.percent', { percent: progress.percent }) : null,
					progress.eta_seconds !== null ? etaText(progress.eta_seconds, t) : null
				].filter((part): part is string => part !== null)
			: []
	);
	/** Ready, or a series with volumes ready while others are still on their way. */
	const listenUrl = $derived(progress?.library_url ?? null);
	/** The sentence under the word, true to "notify me" of this request. */
	const hint = $derived(
		requestHint(standing, { listen: listenUrl !== null, notify: wish?.notify_me ?? null })
	);
	/**
	 * Ready, not possible or no longer requested (also while "Geht gerade nicht" asks whether to
	 * keep it in mind): nothing is left to notify about.
	 */
	const ended = $derived(
		standing !== null && (standing.state === 'ready' || standing.step === null)
	);
	const notPossible = $derived(
		standing !== null && standing.step === null && standing.state !== 'cancelled'
	);
	/** What the person may do with it: withdraw it while it waits. */
	const own = $derived(wish ? ownActions(wish) : null);
	/** "Notify me" belongs to the whole request (a volume switches its series) while it runs. */
	const notify = $derived(
		wish !== null && wish.parent_id === null && typeof wish.notify_me === 'boolean' && !ended
	);
	/** "Problem melden" once the book is there. */
	const report = $derived(
		book !== null && wish !== null && wish.series === null && wish.status === 'fulfilled'
	);
	const hasActions = $derived(
		notPossible || notify || report || (own !== null && own.actions.length > 0)
	);
</script>

<p class="mb-2" data-page="narrow">
	<a
		href={resolve('/app/mine')}
		class="inline-flex items-center gap-1 text-sm text-fg-muted hover:text-fg"
	>
		<ArrowLeft class="size-4" aria-hidden="true" />
		{t('portal.mine.title')}
	</a>
</p>

{#if loadProblem && !wish}
	<PageHeader title={t('app.request.title')} />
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
{:else if !wish || bookAsin}
	<PageHeader title={t('app.request.title')} />
	<p class="text-fg-muted">{t('common.loading')}</p>
{:else}
	<PageHeader
		title={wish.series ? t('wish.seriesTitle', { name: wishTitle(wish) }) : wishTitle(wish)}
	/>

	<div class="grid max-w-3xl gap-6">
		<!-- On phones the cover sits above, so the text keeps the width. -->
		<section
			class="flex flex-col gap-4 rounded-lg border border-border bg-surface-raised px-4 py-4 sm:flex-row"
		>
			<Cover
				url={book?.cover_url ??
					wish.volumes.find((volume) => volume.book?.cover_url)?.book?.cover_url ??
					null}
				size="lg"
				progress={progress ? barFraction(progress) : null}
			/>
			<div class="grid min-w-0 flex-1 content-start gap-1.5">
				{#if book?.subtitle}<p class="text-fg-muted">{book.subtitle}</p>{/if}
				{#if book && book.authors.length > 0}
					<p>{book.authors.map((author) => author.name).join(', ')}</p>
				{/if}
				{#if primarySeries}
					<p class="text-sm">
						{primarySeries.position
							? t('edition.seriesVolume', {
									series: primarySeries.name,
									position: primarySeries.position
								})
							: primarySeries.name}
					</p>
				{/if}
				<p class="flex flex-wrap items-center gap-2 text-sm text-fg-muted">
					<LanguageBadge language={wish.language} />
					{t(`settings.language.${wish.language}`)}
				</p>
				<WishOptions {wish} />
				{#if standing}
					<div class="grid justify-items-start gap-2 pt-2">
						<StateWord {standing} large />
						{#if hint}<p class="text-sm text-fg-muted">{t(hint)}</p>{/if}
						<StepWords {standing} />
						{#if fraction !== null}
							<div class="flex flex-wrap items-center gap-x-3 gap-y-1">
								<div
									class="h-1.5 w-32 overflow-hidden rounded-full bg-surface-sunken"
									role="progressbar"
									aria-label={stateWord(standing, t)}
									aria-valuemin="0"
									aria-valuemax="100"
									aria-valuenow={Math.round(fraction * 100)}
								>
									<div class="h-full bg-info" style:width={`${Math.round(fraction * 100)}%`}></div>
								</div>
								{#if details.length > 0}
									<span class="text-sm text-fg-muted">{details.join(' · ')}</span>
								{/if}
							</div>
						{/if}
						{#if progress?.volumes}<p class="text-sm">{volumeWords(progress.volumes, t)}</p>{/if}
					</div>
				{/if}
				{#if listenUrl}
					<!-- The main action with its sentence; the others follow in one row below. -->
					<div class="pt-2"><ListenButton href={listenUrl} title={wishTitle(wish)} /></div>
				{/if}
				{#if hasActions}
					<!-- Every other action in one row, in every state, before the time at the end. -->
					<div class="flex flex-wrap items-center gap-x-3 gap-y-2 pt-2">
						{#if notPossible}
							<!-- No dead end: back to the own requests. -->
							<a
								href={resolve('/app/mine')}
								class="inline-flex h-button-sm items-center rounded-button px-4 text-[0.9375rem] font-semibold text-fg hover:bg-surface-hover"
							>
								{t('portal.okay')}
							</a>
						{/if}
						{#if notify}<NotifyMe {wish} onchange={changed} portal />{/if}
						{#if own && own.actions.length > 0}
							<WithdrawButton wish={own} onchange={changed} focusAfter={viewHeading} />
						{/if}
						{#if report && book}
							{#key book.id}
								<ReportProblem bookId={book.id} wishId={wish.id} admin={false} portal />
							{/key}
						{/if}
					</div>
				{/if}
				{#if wish.parent_id !== null}
					<p class="pt-1 text-sm">
						<a href={resolve('/app/requests/[id]', { id: String(wish.parent_id) })} class="link">
							{t('app.request.wholeSeries')}
						</a>
					</p>
				{/if}
				<p class="pt-1 text-xs text-fg-muted">
					{t('portal.requested', { when: formatRelative(wish.created_at, i18n.locale) })}
					{#if wish.fulfilled_at}
						· {t('app.request.fulfilled', {
							when: formatRelative(wish.fulfilled_at, i18n.locale)
						})}
					{/if}
				</p>
			</div>
		</section>

		{#if wish.series}
			<section class="grid gap-2" aria-labelledby="volumes-title">
				<h2 id="volumes-title" class="title-section">{t('wish.volumesTitle')}</h2>
				{#if wish.volumes.length === 0}
					<p class="text-fg-muted">{t('portal.noVolumes')}</p>
				{:else}
					<ul class="divide-y divide-border rounded-lg border border-border bg-surface-raised">
						{#each wish.volumes as volume (volume.id)}
							<RequestRow wish={volume} onchange={changed} />
						{/each}
					</ul>
				{/if}
			</section>
		{/if}
	</div>
{/if}
