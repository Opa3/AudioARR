<script lang="ts">
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { getAiUsage } from '#lib/api/ai.ts';
	import { can, isAdmin } from '#lib/api/auth.ts';
	import {
		searchCatalog,
		searchSeries,
		type CatalogHit,
		type Language,
		type SeriesHit
	} from '#lib/api/catalog.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { askMany } from '#lib/api/questions.ts';
	import { getMe, listUsers, type Me, type PortalUser } from '#lib/api/users.ts';
	import {
		approveWishes,
		cancelWishes,
		countWishes,
		createWish,
		listWishes,
		retryWishes,
		wishCauses,
		wishTitle,
		type BulkResult,
		type Wish,
		type WishCause,
		type WishCauses,
		type WishCounts
	} from '#lib/api/wishes.ts';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import WishFromText from '#lib/ai/WishFromText.svelte';
	import { t } from '#lib/i18n/index.svelte.ts';
	import CatalogHitCard from '#lib/wishes/CatalogHitCard.svelte';
	import SeriesHitCard from '#lib/wishes/SeriesHitCard.svelte';
	import WishEntry from '#lib/wishes/WishEntry.svelte';
	import {
		awaitsApproval,
		cancellable,
		failureLines,
		idsThatFit,
		retryable,
		selectable as markable,
		wishCauseFrom,
		wishCauseLabel,
		wishCauseNames
	} from '#lib/wishes/bulk.ts';
	import { busyStatuses } from '#lib/wishes/labels.ts';
	import { forWhom, onBehalf } from '#lib/wishes/onBehalf.svelte.ts';
	import {
		viewCount,
		wishViewFrom,
		wishViewLabel,
		wishViewNames,
		wishViews,
		type WishView
	} from '#lib/wishes/views.ts';
	import { refreshWaiting } from '#lib/wishes/waiting.svelte.ts';
	import { reloadOnLive } from '#lib/live.ts';
	import { Check, ClipboardPaste, Plus, RotateCcw, Search, X } from '@lucide/svelte';
	import { onMount, tick, untrack } from 'svelte';

	type LanguageChoice = Language | 'all';
	type Mode = 'books' | 'series';

	function languageFrom(value: string | null): LanguageChoice | null {
		return value === 'de' || value === 'en' || value === 'all' ? value : null;
	}

	const admin = $derived(isAdmin(page.data.auth?.user));
	// Approvers (AP-180) decide on approvals like admins, without the rest of the admin area.
	const manager = $derived(can(page.data.auth?.user, 'manage_requests'));
	const seesAll = $derived(manager || can(page.data.auth?.user, 'view_requests'));
	/** The view of the list, kept in the address so that other pages can link to one. */
	const view = $derived(wishViewFrom(page.url.searchParams.get('view')) ?? 'all');
	/** Within "Eingriff nötig": only the wishes that need attention for this reason. */
	const cause = $derived(
		view === 'attention' ? wishCauseFrom(page.url.searchParams.get('cause')) : null
	);

	// --- Adding a wish: the search in the catalogue, opened by "Wunsch anlegen" ---------------

	// The search lives in the address, so the back button returns to the same hits.
	const urlQuery = $derived(page.url.searchParams.get('q')?.trim() ?? '');
	const urlLanguage = $derived(languageFrom(page.url.searchParams.get('language')));
	const urlMode = $derived<Mode>(
		page.url.searchParams.get('type') === 'series' ? 'series' : 'books'
	);

	let adding = $state(page.url.searchParams.has('q') || page.url.searchParams.has('add'));
	let fromText = $state(false);
	let query = $state(page.url.searchParams.get('q') ?? '');
	let language = $state<LanguageChoice>(
		languageFrom(page.url.searchParams.get('language')) ?? 'all'
	);
	let mode = $state<Mode>(page.url.searchParams.get('type') === 'series' ? 'series' : 'books');
	let hits = $state<CatalogHit[] | null>(null);
	let seriesHits = $state<SeriesHit[] | null>(null);
	let searching = $state(false);
	let searchProblem = $state<string | null>(null);
	let wishing = $state<string | null>(null);
	let hitProblems = $state<Record<string, string>>({});
	let queryInput = $state<HTMLInputElement | null>(null);

	// "Aus Text anlegen" needs the AI helper; without it there is no button.
	let aiReady = $state(false);
	onMount(async () => {
		if (!admin) return;
		try {
			aiReady = (await getAiUsage()).configured;
		} catch {
			aiReady = false;
		}
	});

	// People who logged in once: the filter of the list and wishing on their behalf (AP-181).
	let users = $state<PortalUser[]>([]);
	onMount(async () => {
		if (!seesAll) return;
		try {
			users = await listUsers();
		} catch {
			// Without the list there is no filter by person and no wishing on behalf.
		}
	});
	const others = $derived(users.filter((user) => user.login !== page.data.auth?.user?.name));
	function userName(user: PortalUser): string {
		return user.display_name && user.display_name !== user.login
			? `${user.display_name} (${user.login})`
			: user.login;
	}

	// Own search language, whether wishes wait for approval, and the limits of portal users.
	let me = $state<Me | null>(null);

	async function loadMe(): Promise<void> {
		try {
			me = await getMe();
		} catch {
			// Searching all languages without the usage line is a fine fallback.
		}
	}

	onMount(async () => {
		await loadMe();
		if (urlLanguage === null && me) language = me.default_language;
	});

	const usage = $derived.by(() => {
		if (!me || admin) return [];
		const parts: string[] = [];
		const { limits, usage: used } = me;
		if (limits.max_open_wishes !== null)
			parts.push(
				t('wishes.usage.open', { count: used.open_wishes, limit: limits.max_open_wishes })
			);
		if (limits.max_wishes_per_week !== null)
			parts.push(
				t('wishes.usage.week', { count: used.wishes_this_week, limit: limits.max_wishes_per_week })
			);
		return parts;
	});

	$effect(() => {
		const q = urlQuery;
		const lang = urlLanguage;
		const kind = urlMode;
		if (q.length >= 2) {
			// A search that arrives by its address ("Suchen oder springen") opens the panel.
			adding = true;
			query = q;
			void runSearch(q, lang === 'all' || lang === null ? null : lang, kind);
		} else {
			hits = null;
			seriesHits = null;
		}
	});

	async function runSearch(q: string, lang: Language | null, kind: Mode): Promise<void> {
		searching = true;
		searchProblem = null;
		hitProblems = {};
		hits = null;
		seriesHits = null;
		try {
			if (kind === 'series') seriesHits = await searchSeries(q, lang);
			else hits = await searchCatalog(q, lang);
		} catch (cause) {
			searchProblem = problemOf(cause).message ?? t('error.network');
		} finally {
			searching = false;
		}
	}

	/** The address of the page: the view of the list, its reason, and the search in the catalogue. */
	function address(
		next: WishView,
		catalog: boolean,
		reason: WishCause | null = next === 'attention' ? cause : null
	): string {
		const q = query.trim();
		const search = new URLSearchParams({
			...(next !== 'all' ? { view: next } : {}),
			...(next === 'attention' && reason ? { cause: reason } : {}),
			...(catalog && q.length >= 2
				? { q, language, ...(mode === 'series' ? { type: 'series' } : {}) }
				: {})
		}).toString();
		return search ? resolve(`/wishes?${search}`) : resolve('/wishes');
	}

	/** Switching between books and series searches again right away. */
	async function switchMode(next: Mode): Promise<void> {
		mode = next;
		if (query.trim().length >= 2) await navigate();
	}

	async function submit(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		await navigate();
	}

	async function navigate(): Promise<void> {
		if (query.trim().length < 2) return;
		// eslint-disable-next-line svelte/no-navigation-without-resolve -- resolved in address()
		await goto(address(view, true), { reset: false });
	}

	async function toggleAdding(): Promise<void> {
		adding = !adding;
		if (adding) {
			fromText = false;
			await tick();
			queryInput?.focus();
		} else if (urlQuery) {
			// Closed: the hits go, and with them the search in the address.
			query = '';
			// eslint-disable-next-line svelte/no-navigation-without-resolve -- resolved in address()
			await goto(address(view, false), { reset: false, replace: true });
		}
	}

	function toggleFromText(): void {
		fromText = !fromText;
		if (fromText) adding = false;
	}

	async function wish(hit: CatalogHit, pin: boolean): Promise<void> {
		wishing = hit.asin;
		delete hitProblems[hit.asin];
		try {
			const created = await createWish({
				edition_asin: hit.asin,
				pin_edition: pin,
				...(manager ? forWhom() : {})
			});
			hit.wish = { id: created.id, status: created.status };
			hit.book_id = created.book?.id ?? hit.book_id;
			await Promise.all([reload(), loadMe()]);
		} catch (cause) {
			hitProblems[hit.asin] = problemOf(cause).message ?? t('error.network');
		} finally {
			wishing = null;
		}
	}

	// --- The list: one view at a time, with the numbers of all views -------------------------

	const PAGE = 50;
	/** Only the wishes of this login; '' for everyone. */
	let requester = $state('');
	/** Typed into "In Wünschen suchen", and what the list was last asked for. */
	let find = $state('');
	let finding = $state('');
	let limit = $state(PAGE);
	let wishes = $state<Wish[] | null>(null);
	let counts = $state<WishCounts | null>(null);
	/** The numbers of all wishes, whatever person or text narrows the list. */
	let overall = $state<WishCounts | null>(null);
	let listProblem = $state<string | null>(null);
	let loadingMore = $state(false);
	/** How many wishes need attention for which reason, in "Eingriff nötig". */
	let causeCounts = $state<WishCauses | null>(null);
	/** Wishes chosen to be approved, rejected, tried again or cancelled together (AP-181). */
	let selected = $state<number[]>([]);

	const narrowed = $derived(requester !== '' || finding !== '');
	const total = $derived(
		cause && causeCounts ? causeCounts.by_cause[cause] : counts ? viewCount(view, counts) : null
	);

	// Typing asks once the keys rest.
	$effect(() => {
		const typed = find.trim();
		const timer = setTimeout(() => (finding = typed), 250);
		return () => clearTimeout(timer);
	});

	async function loadWishes(): Promise<void> {
		const scope = { requestedBy: requester || null, text: finding };
		// In "Alle" what waits for a person comes first; within a view the newest.
		const sort = view === 'all' ? 'urgency' : 'newest';
		try {
			const [listed, counted, everything, reasons] = await Promise.all([
				listWishes(wishViews[view], { ...scope, sort, limit, cause }),
				seesAll ? countWishes(scope) : null,
				seesAll && (scope.requestedBy || scope.text) ? countWishes() : null,
				seesAll && view === 'attention' ? wishCauses(scope) : null
			]);
			wishes = listed;
			counts = counted;
			overall = everything ?? counted;
			causeCounts = reasons;
			// The number in the navigation leaves out what waits for an answer of the person.
			if (manager) void refreshWaiting();
			selected = selected.filter((id) => listed.some((item) => item.id === id && markable(item)));
			listProblem = null;
		} catch (cause) {
			listProblem = problemOf(cause).message ?? t('error.network');
		}
	}

	/** After a change: the list as far as it is loaded, and the numbers. */
	function reload(): Promise<void> {
		return loadWishes();
	}

	// Another view, person or text starts at the top again.
	$effect(() => {
		void view;
		void cause;
		void requester;
		void finding;
		untrack(() => {
			limit = PAGE;
			selected = [];
			void loadWishes();
		});
	});

	async function loadMore(): Promise<void> {
		loadingMore = true;
		limit += PAGE;
		await loadWishes();
		loadingMore = false;
	}

	async function pickView(next: WishView): Promise<void> {
		if (next === view) return;
		// eslint-disable-next-line svelte/no-navigation-without-resolve -- resolved in address()
		await goto(address(next, urlQuery !== ''), { reset: false, replace: true });
	}

	// While AudioARR works on a wish on its own, keep the list current.
	const working = $derived(wishes?.some((item) => busyStatuses.includes(item.status)) ?? false);
	$effect(() => {
		if (!working) return;
		const timer = setInterval(loadWishes, 10_000);
		return () => clearInterval(timer);
	});

	// Something happened to a wish: show it at once (docs/oberflaeche.md#live-aktualisierung).
	$effect(() =>
		reloadOnLive(() => void loadWishes(), {
			kinds: ['wish.', 'release.', 'download.', 'import.']
		})
	);

	/** A wish changed in its row: show it at once, then ask where it stands in the list. */
	function changed(next: Wish): void {
		if (!admin) void loadMe();
		const index = wishes?.findIndex((item) => item.id === next.id) ?? -1;
		if (wishes && index >= 0) wishes[index] = next;
		void loadWishes();
	}

	async function pickCause(next: WishCause | null): Promise<void> {
		if (next === cause) return;
		// eslint-disable-next-line svelte/no-navigation-without-resolve -- resolved in address()
		await goto(address('attention', urlQuery !== '', next), { reset: false, replace: true });
	}

	// --- Several wishes at once: approve, turn down (AP-181), try again, cancel -------------------

	type BulkAction = 'approve' | 'reject' | 'retry' | 'cancel';

	let bulkBusy = $state(false);
	let bulkProblems = $state<string[]>([]);
	let bulkDone = $state(0);
	let rejecting = $state(false);
	let cancelling = $state(false);
	let rejectReason = $state('');
	const selectable = $derived(manager ? (wishes ?? []).filter(markable) : []);
	const allSelected = $derived(selectable.length > 0 && selected.length === selectable.length);
	const someSelected = $derived(selected.length > 0 && !allSelected);

	// What each button of the bar touches: the chosen wishes it fits.
	const toApprove = $derived(idsThatFit(wishes ?? [], selected, awaitsApproval));
	const toRetry = $derived(idsThatFit(wishes ?? [], selected, retryable));
	const toCancel = $derived(idsThatFit(wishes ?? [], selected, cancellable));
	const cancelTitles = $derived(
		toCancel
			.map((id) => wishes?.find((item) => item.id === id))
			.map((item) => (item ? wishTitle(item) : ''))
	);

	function select(id: number, on: boolean): void {
		selected = on
			? [...selected.filter((item) => item !== id), id]
			: selected.filter((item) => item !== id);
	}

	function closePanels(): void {
		rejecting = false;
		cancelling = false;
	}

	async function decideSelected(action: BulkAction): Promise<void> {
		bulkBusy = true;
		bulkProblems = [];
		bulkDone = 0;
		try {
			let result: BulkResult;
			if (action === 'approve') result = await approveWishes(toApprove);
			else if (action === 'reject')
				result = await askMany(toApprove, 'not_possible', rejectReason.trim() || null);
			else if (action === 'retry') result = await retryWishes(toRetry);
			else result = await cancelWishes(toCancel);
			bulkProblems = failureLines(result, wishes ?? []);
			bulkDone = result.done.length;
			selected = selected.filter((id) => !result.done.includes(id));
			closePanels();
			rejectReason = '';
			await loadWishes();
		} catch (cause) {
			bulkProblems = [problemOf(cause).message ?? t('error.network')];
		} finally {
			bulkBusy = false;
		}
	}

	// --- Layout: a table where the list is wide enough, stacked entries elsewhere -------------

	// A guess until the list is measured, so that it does not jump on the first frame.
	let width = $state(
		typeof window === 'undefined'
			? 1100
			: window.innerWidth - (window.innerWidth >= 1024 ? 296 : 32)
	);
	const asTable = $derived(width >= 848);
	const withCreated = $derived(width >= 1056);

	const emptyText = $derived(
		narrowed
			? t('wishes.emptyFiltered')
			: view === 'all'
				? t('wishes.empty')
				: t('wishes.emptyView')
	);

	const inputClass = 'h-9 rounded-md border border-border bg-surface px-3 text-sm';
	const outline =
		'inline-flex h-9.5 items-center gap-2 rounded-md border border-border-strong px-4 text-sm font-bold hover:bg-surface-hover aria-expanded:bg-surface-hover';
	const primary =
		'inline-flex h-9.5 items-center gap-1.5 rounded-md bg-accent px-4 text-sm font-bold text-accent-fg';
	const head = 'px-[0.4375rem] py-2.5 text-left text-[0.78125rem] font-semibold text-fg-muted';
</script>

<PageHeader
	title={t('wishes.title')}
	note={overall && seesAll
		? t('wishes.summary', {
				total: overall.total,
				waiting: overall.by_status.awaiting_approval
			})
		: undefined}
>
	{#snippet actions()}
		<div class="flex flex-wrap gap-2" data-tour="wishes-search">
			{#if aiReady}
				<button
					type="button"
					onclick={toggleFromText}
					aria-expanded={fromText}
					aria-controls={fromText ? 'wish-from-text' : undefined}
					class={outline}
				>
					<ClipboardPaste class="size-4" aria-hidden="true" />
					{t('wishes.addFromText')}
				</button>
			{/if}
			<button
				type="button"
				onclick={toggleAdding}
				aria-expanded={adding}
				aria-controls={adding ? 'wish-add' : undefined}
				class={primary}
			>
				<Plus class="size-4" strokeWidth={2.6} aria-hidden="true" />
				{t('wishes.add')}
			</button>
		</div>
	{/snippet}
</PageHeader>

{#if adding}
	<section
		id="wish-add"
		class="mb-6 grid grid-cols-1 gap-3 rounded-lg border border-border bg-surface-raised p-4"
		aria-labelledby="catalog-title"
	>
		<h2 id="catalog-title" class="sr-only">{t('catalog.title')}</h2>
		<form onsubmit={submit} class="flex flex-wrap gap-2" role="search">
			<div
				class="flex h-9 overflow-hidden rounded-md border border-border text-sm"
				role="group"
				aria-label={t('catalog.mode')}
			>
				{#each ['books', 'series'] as const as choice (choice)}
					<button
						type="button"
						onclick={() => switchMode(choice)}
						aria-pressed={mode === choice}
						class={[
							'px-3 font-semibold',
							mode === choice ? 'bg-accent-soft text-fg' : 'text-fg-muted hover:text-fg'
						]}
					>
						{t(choice === 'books' ? 'catalog.mode.books' : 'catalog.mode.series')}
					</button>
				{/each}
			</div>
			<label class="sr-only" for="catalog-query">{t('catalog.query')}</label>
			<input
				bind:this={queryInput}
				id="catalog-query"
				type="search"
				bind:value={query}
				minlength="2"
				maxlength="200"
				placeholder={t(mode === 'series' ? 'catalog.seriesPlaceholder' : 'catalog.placeholder')}
				autocomplete="off"
				class={[inputClass, 'min-w-0 flex-1 basis-64']}
			/>
			<label class="sr-only" for="catalog-language">{t('catalog.language')}</label>
			<select id="catalog-language" bind:value={language} class={inputClass}>
				<option value="all">{t('catalog.allLanguages')}</option>
				<option value="de">{t('settings.language.de')}</option>
				<option value="en">{t('settings.language.en')}</option>
			</select>
			<button
				type="submit"
				disabled={searching || query.trim().length < 2}
				class="inline-flex h-9 items-center gap-1.5 rounded-md bg-accent px-3.5 text-sm font-bold text-accent-fg disabled:opacity-50"
			>
				<Search class="size-4" aria-hidden="true" />
				{t('catalog.search')}
			</button>
		</form>
		<p class="text-sm text-fg-muted">
			{t(mode === 'series' ? 'catalog.seriesHelp' : 'catalog.help')}
			{#if me?.requires_approval}{t('wishes.portalNote')}{/if}
		</p>
		{#if usage.length > 0}
			<p class="text-sm text-fg-muted">{usage.join(' · ')}</p>
		{/if}
		{#if manager && others.length > 0}
			<div class="flex flex-wrap items-center gap-2 text-sm">
				<label for="wish-on-behalf">{t('wishes.onBehalf')}</label>
				<select id="wish-on-behalf" bind:value={onBehalf.login} class={inputClass}>
					<option value="">{t('wishes.onBehalf.self')}</option>
					{#each others as user (user.id)}
						<option value={user.login}>{userName(user)}</option>
					{/each}
				</select>
				{#if onBehalf.login}
					<span class="text-fg-muted">{t('wishes.onBehalf.help', { name: onBehalf.login })}</span>
				{/if}
			</div>
		{/if}

		{#if searching}
			<p class="text-fg-muted" aria-live="polite">{t('catalog.searching')}</p>
		{:else if searchProblem}
			<p class="text-danger" role="alert">{searchProblem}</p>
		{:else if seriesHits}
			{#if seriesHits.length === 0}
				<p class="text-fg-muted">{t('catalog.noSeries', { query: urlQuery })}</p>
			{:else}
				<div
					class="divide-y divide-border rounded-lg border border-border bg-surface"
					aria-live="polite"
				>
					{#each seriesHits as hit (hit.asin)}
						<SeriesHitCard {hit} />
					{/each}
				</div>
			{/if}
		{:else if hits}
			{#if hits.length === 0}
				<p class="text-fg-muted">{t('catalog.noHits', { query: urlQuery })}</p>
			{:else}
				{#if hits.some((hit) => hit.source === 'audiobookshelf')}
					<p class="text-sm text-fg-muted" role="status">{t('catalog.fallback')}</p>
				{/if}
				<div
					class="divide-y divide-border rounded-lg border border-border bg-surface"
					aria-live="polite"
				>
					{#each hits as hit (hit.asin)}
						<CatalogHitCard
							{hit}
							busy={wishing === hit.asin}
							problem={hitProblems[hit.asin] ?? null}
							onwish={(pin) => wish(hit, pin)}
						/>
					{/each}
				</div>
			{/if}
		{/if}
	</section>
{/if}

{#if admin && fromText}
	<div id="wish-from-text" class="mb-6">
		<WishFromText language={language === 'all' ? null : language} onwished={() => reload()} />
	</div>
{/if}

<section aria-label={t(seesAll ? 'wishes.listAll' : 'wishes.list')}>
	<!-- The views with their numbers; at the side one person and a text narrow the list. -->
	<div class="flex flex-wrap items-center gap-x-6 border-b border-border">
		<div
			class="-mb-px flex min-w-0 flex-[1_1_32rem] gap-x-6 overflow-x-auto"
			role="group"
			aria-label={t('wishes.views')}
		>
			{#each wishViewNames as name (name)}
				<button
					type="button"
					onclick={() => pickView(name)}
					aria-pressed={view === name}
					class={[
						'inline-flex h-10.5 shrink-0 items-center gap-1.5 border-b-2 text-sm font-semibold whitespace-nowrap',
						view === name ? 'border-fg text-fg' : 'border-transparent text-fg-muted hover:text-fg'
					]}
				>
					{t(wishViewLabel[name])}
					{#if counts}
						<span class="text-[0.78125rem] font-medium text-fg-faint tabular-nums">
							{viewCount(name, counts)}
						</span>
					{/if}
				</button>
			{/each}
		</div>
		<div class="flex flex-[0_1_auto] flex-wrap items-center gap-2 py-1">
			{#if seesAll && users.length > 0}
				<label class="sr-only" for="wishes-requester">{t('wishes.filter.requester')}</label>
				<select
					id="wishes-requester"
					bind:value={requester}
					class="h-8.5 max-w-44 rounded-md border border-border bg-surface-raised px-2 text-[0.84375rem]"
				>
					<option value="">{t('wishes.filter.everyone')}</option>
					{#each users as user (user.id)}
						<option value={user.login}>{userName(user)}</option>
					{/each}
				</select>
			{/if}
			<div
				class="flex h-8.5 w-56 items-center gap-2 rounded-md border border-border bg-surface-raised px-2.5 text-fg-faint focus-within:border-border-strong"
			>
				<Search class="size-[0.9375rem] shrink-0" aria-hidden="true" />
				<label class="sr-only" for="wishes-find">{t('wishes.find')}</label>
				<input
					id="wishes-find"
					type="search"
					bind:value={find}
					maxlength="200"
					placeholder={t('wishes.find')}
					autocomplete="off"
					class="min-w-0 flex-1 border-0 bg-transparent p-0 text-[0.84375rem] text-fg outline-none placeholder:text-fg-faint focus:ring-0"
				/>
			</div>
		</div>
	</div>

	{#if view === 'attention' && causeCounts && counts && viewCount('attention', counts) > 0}
		<div
			class="mt-3 flex flex-wrap items-center gap-2"
			role="group"
			aria-label={t('wishes.causes')}
		>
			{#each [null, ...wishCauseNames] as name (name ?? 'all')}
				<button
					type="button"
					onclick={() => pickCause(name)}
					aria-pressed={cause === name}
					class={[
						'inline-flex h-8 items-center gap-1.5 rounded-full border px-3 text-[0.84375rem] font-semibold',
						cause === name
							? 'border-fg bg-surface-raised text-fg'
							: 'border-border text-fg-muted hover:border-border-strong hover:text-fg'
					]}
				>
					{t(name ? wishCauseLabel[name] : 'wishes.cause.all')}
					<span class="text-[0.78125rem] font-medium text-fg-faint tabular-nums">
						{name ? causeCounts.by_cause[name] : viewCount('attention', counts)}
					</span>
				</button>
			{/each}
		</div>
	{/if}

	{#if selected.length > 0}
		<div
			class="mt-3.5 flex flex-wrap items-center gap-2 rounded-md bg-surface-hover py-2 pr-2 pl-4"
			role="region"
			aria-label={t('wishes.selection')}
		>
			<span class="font-bold tabular-nums">
				{t('wishes.selected', { count: selected.length })}
			</span>
			<button
				type="button"
				onclick={() => {
					selected = [];
					closePanels();
				}}
				class="h-8.5 px-2 text-[0.84375rem] font-semibold text-fg-muted hover:text-fg"
			>
				{t('wishes.clearSelection')}
			</button>
			<span class="flex-1"></span>
			{#if toApprove.length > 0}
				<button
					type="button"
					disabled={bulkBusy}
					onclick={() => {
						cancelling = false;
						rejecting = !rejecting;
					}}
					aria-expanded={rejecting}
					class="inline-flex h-8.5 items-center rounded-md border border-border-strong px-3.5 text-sm font-bold disabled:opacity-50"
				>
					{t('questions.admin.bulk')}
				</button>
				<button
					type="button"
					disabled={bulkBusy}
					onclick={() => decideSelected('approve')}
					class="inline-flex h-8.5 items-center gap-1.5 rounded-md bg-accent px-3.5 text-sm font-bold text-accent-fg disabled:opacity-50"
				>
					<Check class="size-4" strokeWidth={2.8} aria-hidden="true" />
					{t('wishes.approveSelected', { count: toApprove.length })}
				</button>
			{/if}
			{#if toRetry.length > 0}
				<button
					type="button"
					disabled={bulkBusy}
					onclick={() => decideSelected('retry')}
					class="inline-flex h-8.5 items-center gap-1.5 rounded-md bg-accent px-3.5 text-sm font-bold text-accent-fg disabled:opacity-50"
				>
					<RotateCcw class="size-4" strokeWidth={2.4} aria-hidden="true" />
					{t('wishes.retrySelected', { count: toRetry.length })}
				</button>
			{/if}
			{#if toCancel.length > 0}
				<button
					type="button"
					disabled={bulkBusy}
					onclick={() => {
						rejecting = false;
						cancelling = !cancelling;
					}}
					aria-expanded={cancelling}
					class="inline-flex h-8.5 items-center gap-1.5 rounded-md border border-border-strong px-3.5 text-sm font-bold disabled:opacity-50"
				>
					<X class="size-4" strokeWidth={2.4} aria-hidden="true" />
					{t('wishes.cancelSelected', { count: toCancel.length })}
				</button>
			{/if}
			{#if rejecting && toApprove.length > 0}
				<form
					onsubmit={(event) => {
						event.preventDefault();
						void decideSelected('reject');
					}}
					class="flex w-full flex-wrap gap-2 pt-1"
				>
					<input
						bind:value={rejectReason}
						maxlength="1000"
						placeholder={t('questions.admin.bulkReason')}
						aria-label={t('questions.admin.bulkReason')}
						class={[inputClass, 'min-w-0 flex-1 basis-64']}
					/>
					<button
						type="submit"
						disabled={bulkBusy}
						class="inline-flex h-9 items-center rounded-md border border-danger px-3.5 text-sm font-bold text-danger disabled:opacity-50"
					>
						{t('questions.admin.bulkSend')}
					</button>
					<button
						type="button"
						onclick={() => (rejecting = false)}
						class="inline-flex h-9 items-center rounded-md px-3 text-sm font-semibold text-fg-muted hover:text-fg"
					>
						{t('wish.action.keep')}
					</button>
				</form>
			{/if}
			{#if cancelling && toCancel.length > 0}
				<div class="w-full pt-1" role="group" aria-label={t('wishes.cancelAsk')}>
					<p class="font-bold">{t('wishes.cancelAsk')}</p>
					<ul class="mt-1 text-[0.84375rem] text-fg-muted">
						{#each cancelTitles.slice(0, 5) as title, index (index)}
							<li class="truncate">{title}</li>
						{/each}
						{#if cancelTitles.length > 5}
							<li>{t('wishes.cancelMore', { count: cancelTitles.length - 5 })}</li>
						{/if}
					</ul>
					<p class="mt-1.5 text-[0.84375rem] text-fg-muted">{t('wishes.cancelNote')}</p>
					<div class="mt-2 flex flex-wrap gap-2">
						<button
							type="button"
							disabled={bulkBusy}
							onclick={() => decideSelected('cancel')}
							class="inline-flex h-9 items-center rounded-md border border-danger px-3.5 text-sm font-bold text-danger disabled:opacity-50"
						>
							{t('wishes.cancelConfirm', { count: toCancel.length })}
						</button>
						<button
							type="button"
							onclick={() => (cancelling = false)}
							class="inline-flex h-9 items-center rounded-md px-3 text-sm font-semibold text-fg-muted hover:text-fg"
						>
							{t('wish.action.keep')}
						</button>
					</div>
				</div>
			{/if}
		</div>
	{/if}
	{#if bulkDone > 0}
		<p class="mt-2 text-sm text-fg-muted" role="status">
			{t('wishes.bulkDone', { count: bulkDone })}
		</p>
	{/if}
	{#each bulkProblems as message (message)}
		<p class="mt-2 text-sm text-danger" role="alert">{message}</p>
	{/each}

	<div bind:clientWidth={width} class="mt-3.5 rounded-lg border border-border">
		{#if listProblem}
			<p class="px-3.5 py-6 text-danger" role="alert">{listProblem}</p>
		{:else if wishes === null}
			<p class="px-3.5 py-6 text-fg-muted">{t('common.loading')}</p>
		{:else if wishes.length === 0}
			<p class="px-3.5 py-8 text-center text-fg-muted">{emptyText}</p>
		{:else if asTable}
			<table class="w-full table-fixed border-collapse">
				<colgroup>
					{#if manager}<col class="w-[2.5625rem]" />{/if}
					<col class={manager ? 'w-[3.375rem]' : 'w-[3.8125rem]'} />
					<col />
					<col class={withCreated ? 'w-32' : 'w-28'} />
					<col class={withCreated ? 'w-[11.5rem]' : 'w-[10.5rem]'} />
					<col class={withCreated ? 'w-48' : 'w-32'} />
					{#if withCreated}<col class="w-[7.25rem]" />{/if}
					<col class="w-[11.5rem]" />
				</colgroup>
				<thead class="bg-surface-raised">
					<tr>
						{#if manager}
							<th scope="col" class={[head, 'rounded-tl-lg pl-3.5']}>
								{#if selectable.length > 0}
									<input
										type="checkbox"
										checked={allSelected}
										indeterminate={someSelected}
										onchange={(event) =>
											(selected = event.currentTarget.checked
												? selectable.map((item) => item.id)
												: [])}
										aria-label={t('wishes.selectAll')}
										class="block size-5"
									/>
								{/if}
							</th>
						{/if}
						<th scope="col" colspan="2" class={[head, !manager && 'rounded-tl-lg pl-3.5']}>
							{t('wishes.col.book')}
						</th>
						<th scope="col" class={head}>{t('wishes.col.by')}</th>
						<th scope="col" class={head}>{t('wishes.col.status')}</th>
						<th scope="col" class={head}>{t('wishes.col.progress')}</th>
						{#if withCreated}<th scope="col" class={head}>{t('wishes.col.created')}</th>{/if}
						<th scope="col" class={[head, 'rounded-tr-lg pr-3.5 text-right']}>
							{t('wishes.col.actions')}
						</th>
					</tr>
				</thead>
				<tbody>
					{#each wishes as item (item.id)}
						<WishEntry
							wish={item}
							layout="row"
							pick={manager}
							created={withCreated}
							selected={selected.includes(item.id)}
							onselect={manager ? (on) => select(item.id, on) : undefined}
							onchange={changed}
						/>
					{/each}
				</tbody>
			</table>
		{:else}
			{#if selectable.length > 0}
				<label
					class="flex items-center gap-2.5 border-b border-border bg-surface-raised px-3.5 py-2.5 text-[0.84375rem] font-semibold text-fg-muted"
				>
					<input
						type="checkbox"
						checked={allSelected}
						indeterminate={someSelected}
						onchange={(event) =>
							(selected = event.currentTarget.checked ? selectable.map((item) => item.id) : [])}
						class="size-5"
					/>
					{t('wishes.selectAll')}
				</label>
			{/if}
			<ul>
				{#each wishes as item (item.id)}
					<WishEntry
						wish={item}
						layout="card"
						selected={selected.includes(item.id)}
						onselect={manager ? (on) => select(item.id, on) : undefined}
						onchange={changed}
					/>
				{/each}
			</ul>
		{/if}
		{#if wishes && wishes.length > 0}
			<div
				class="flex min-h-12.5 items-center gap-3 border-t border-border px-3.5 py-2 text-[0.8125rem] text-fg-muted"
			>
				<span class="flex-1 tabular-nums">
					{total === null
						? ''
						: t('wishes.shown', { shown: Math.min(wishes.length, total), total })}
				</span>
				{#if total !== null ? wishes.length < total : wishes.length >= limit}
					<button
						type="button"
						disabled={loadingMore}
						onclick={loadMore}
						class="inline-flex h-7.5 items-center rounded-[5px] border border-border-strong px-3 text-[0.8125rem] font-bold text-fg hover:bg-surface-hover disabled:opacity-50"
					>
						{t('wishes.more')}
					</button>
				{/if}
			</div>
		{/if}
	</div>
</section>
