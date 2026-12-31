<script lang="ts">
	import { searchCatalog, type CatalogHit, type Language } from '#lib/api/catalog.ts';
	import {
		linkItem,
		trashItem,
		type LinkResult,
		type LinkTarget,
		type UnmatchedItem
	} from '#lib/api/inventory.ts';
	import type { BookHit, OwnBookResult } from '#lib/api/ownBooks.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import LanguageBadge from '#lib/components/LanguageBadge.svelte';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Cover from '#lib/wishes/Cover.svelte';
	import { Search, Trash2 } from '@lucide/svelte';
	import OtherSources from './OtherSources.svelte';
	import { draftFromHit, draftFromItem, hasFittingHit, type Draft } from './ownBook';
	import OwnBookForm from './OwnBookForm.svelte';

	let {
		item,
		ontrashed,
		onlinked,
		trashable = true
	}: {
		item: UnmatchedItem;
		/** The folder went into the trash of the library; the page takes it out of the list. */
		ontrashed?: (id: number) => void;
		/** The folder is linked to a book now. */
		onlinked?: (result: LinkResult) => void;
		/** Offer to put the folder into the trash (not for folders that have a book). */
		trashable?: boolean;
	} = $props();

	const ASIN = /^[A-Z0-9]{10}$/;

	let searching = $state(false);
	// Taken over once; the person edits it from there.
	// svelte-ignore state_referenced_locally
	let query = $state([item.title, item.authors[0]].filter(Boolean).join(' '));
	// svelte-ignore state_referenced_locally
	let language = $state<Language | ''>(item.language ?? '');
	let hits = $state<CatalogHit[] | null>(null);
	let busy = $state(false);
	let problem = $state<string | null>(null);
	let linked = $state<LinkResult | null>(null);
	let linkedTitle = $state('');
	let confirmTrash = $state(false);
	/** What was searched last; `round` starts the other sources over with every search. */
	let searched = $state<{ query: string; language: Language | null; round: number } | null>(null);
	let draft = $state<Draft | null>(null);
	let reused = $state(false);

	const typedAsin = $derived(
		ASIN.test(query.trim().toUpperCase()) ? query.trim().toUpperCase() : null
	);

	async function search(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		if (query.trim().length < 2) return;
		busy = true;
		problem = null;
		const asked = {
			query: query.trim(),
			language: language || null,
			round: (searched?.round ?? 0) + 1
		};
		try {
			hits = await searchCatalog(asked.query, asked.language);
			searched = asked;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	async function link(target: LinkTarget, title: string): Promise<void> {
		busy = true;
		problem = null;
		try {
			linked = await linkItem(item.id, target);
			linkedTitle = title;
			onlinked?.(linked);
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	function pick(hit: BookHit): void {
		draft = draftFromHit(hit, item);
	}

	function created(result: OwnBookResult): void {
		linked = result;
		linkedTitle = result.title;
		reused = !result.created;
		draft = null;
		onlinked?.(result);
	}

	async function putAway(): Promise<void> {
		busy = true;
		problem = null;
		try {
			await trashItem(item.id);
			ontrashed?.(item.id);
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
			confirmTrash = false;
		}
	}

	function seriesText(entry: { name: string; sequence: string | null }): string {
		return entry.sequence ? `${entry.name} #${entry.sequence}` : entry.name;
	}

	const button =
		'rounded-md border border-border px-3 py-1 text-sm hover:bg-surface-sunken disabled:opacity-50';
</script>

<li class="grid gap-2 px-4 py-3">
	<p class="font-mono text-sm break-all">{item.path}</p>
	{#if item.title || item.authors.length > 0}
		<p class="text-sm">
			{#if item.title}<span class="font-medium">{item.title}</span>{/if}
			{#if item.authors.length > 0}
				<span class="text-fg-muted">· {item.authors.join(', ')}</span>
			{/if}
			{#if item.series.length > 0}
				<span class="text-fg-muted">· {item.series.map(seriesText).join(', ')}</span>
			{/if}
			<LanguageBadge language={item.language} />
			{#if item.asin}<span class="text-fg-muted">· {item.asin}</span>{/if}
		</p>
	{/if}
	{#if item.lookup_failed}
		<p class="text-sm text-warn">{t('unmatched.lookupFailed', { reason: item.lookup_failed })}</p>
	{/if}
	{#if item.open_reason && !linked}
		<p class="text-sm text-fg-muted">
			{t('unmatched.openReason', { reason: item.open_reason })}
		</p>
	{/if}
	{#if item.other_language}
		<p class="text-sm text-fg-muted">{t('unmatched.otherLanguage')}</p>
	{/if}

	{#if linked}
		<p class="text-sm text-ok" role="status">
			{t('unmatched.linked', { title: linkedTitle })}
			{#if reused}
				{t('ownBook.reused')}
			{/if}
			{#if linked.wishes_fulfilled.length > 0}
				{t('inventory.wishesFulfilled', { count: linked.wishes_fulfilled.length })}
			{/if}
		</p>
	{:else}
		<div class="flex flex-wrap items-center gap-2">
			{#if item.asin}
				<button
					type="button"
					onclick={() => item.asin && link({ edition_asin: item.asin }, item.title ?? item.asin)}
					disabled={busy}
					class={button}
				>
					{t('unmatched.linkAsin', { asin: item.asin })}
				</button>
			{/if}
			{#if !searching}
				<button type="button" onclick={() => (searching = true)} class={button}>
					{t('unmatched.search')}
				</button>
			{/if}
			{#if trashable && !draft}
				<!-- Only for folders without a book, like the trash. -->
				<button type="button" onclick={() => (draft = draftFromItem(item))} class={button}>
					{t('ownBook.button')}
				</button>
			{/if}
			{#if !trashable}
				<!-- A folder with a book is linked anew, not put away here. -->
			{:else if confirmTrash}
				<span class="flex flex-wrap items-center gap-2 text-sm">
					<span>{t('unmatched.trash.confirm')}</span>
					<button
						type="button"
						onclick={putAway}
						disabled={busy}
						class="rounded-md border border-danger px-3 py-1 text-sm font-medium text-danger hover:bg-surface-sunken disabled:opacity-50"
					>
						{t('unmatched.trash.yes')}
					</button>
					<button
						type="button"
						onclick={() => (confirmTrash = false)}
						disabled={busy}
						class={button}
					>
						{t('common.no')}
					</button>
				</span>
			{:else}
				<button
					type="button"
					onclick={() => (confirmTrash = true)}
					disabled={busy}
					class={[button, 'inline-flex items-center gap-1.5 sm:ml-auto']}
				>
					<Trash2 class="size-4" aria-hidden="true" />
					{t('unmatched.trash.button')}
				</button>
			{/if}
		</div>

		{#if searching}
			<form onsubmit={search} class="flex flex-wrap gap-2" role="search">
				<label class="sr-only" for={`unmatched-query-${item.id}`}>{t('unmatched.query')}</label>
				<input
					id={`unmatched-query-${item.id}`}
					type="search"
					bind:value={query}
					maxlength="200"
					placeholder={t('unmatched.query')}
					autocomplete="off"
					class="min-w-0 flex-1 basis-64 rounded-md border border-border bg-surface px-3 py-1.5 text-sm"
				/>
				<label class="sr-only" for={`unmatched-language-${item.id}`}>{t('catalog.language')}</label>
				<select
					id={`unmatched-language-${item.id}`}
					bind:value={language}
					class="rounded-md border border-border bg-surface px-2 py-1.5 text-sm"
				>
					<option value="">{t('catalog.allLanguages')}</option>
					<option value="de">{t('settings.language.de')}</option>
					<option value="en">{t('settings.language.en')}</option>
				</select>
				<button
					type="submit"
					disabled={busy || query.trim().length < 2}
					class="inline-flex items-center gap-1.5 rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50"
				>
					<Search class="size-4" aria-hidden="true" />
					{t('catalog.search')}
				</button>
				{#if typedAsin}
					<button
						type="button"
						onclick={() => typedAsin && link({ edition_asin: typedAsin }, typedAsin)}
						disabled={busy}
						class={button}
					>
						{t('unmatched.linkAsin', { asin: typedAsin })}
					</button>
				{/if}
			</form>
			{#if hits !== null}
				{#if hits.length === 0}
					<p class="text-sm text-fg-muted">{t('catalog.noHits', { query: query.trim() })}</p>
				{:else}
					<ul class="grid gap-1.5">
						{#each hits as hit (hit.asin)}
							<li
								class="flex items-center gap-3 rounded-md border border-border bg-surface px-3 py-2"
							>
								<Cover url={hit.cover_url} size="sm" />
								<div class="grid min-w-0 flex-1 gap-0.5 text-sm">
									<p class="font-medium">
										<LanguageBadge language={hit.language} expected={item.language} />
										{hit.title}
									</p>
									<p class="text-fg-muted">
										{hit.authors.join(', ')}
										{#if hit.series[0]}
											· {hit.series[0].position
												? t('edition.seriesVolume', {
														series: hit.series[0].name,
														position: hit.series[0].position
													})
												: hit.series[0].name}
										{/if}
										{#if hit.abridged}· {t('edition.abridged')}{/if}
										· {hit.asin}
									</p>
								</div>
								<button
									type="button"
									onclick={() => link({ edition_asin: hit.asin }, hit.title)}
									disabled={busy}
									class={button}
								>
									{t('unmatched.link')}
								</button>
							</li>
						{/each}
					</ul>
				{/if}
			{/if}
			{#if trashable && hits !== null && searched && !ASIN.test(searched.query.toUpperCase())}
				{#key searched.round}
					<OtherSources
						query={searched.query}
						language={searched.language}
						expected={item.language}
						automatic={!hasFittingHit(hits, item.title, searched.query)}
						onpick={pick}
					/>
				{/key}
			{/if}
		{/if}
		{#if draft}
			{#key draft}
				<OwnBookForm
					itemId={item.id}
					initial={draft}
					oncreated={created}
					oncancel={() => (draft = null)}
				/>
			{/key}
		{/if}
	{/if}
	{#if problem}
		<p class="text-sm text-danger" role="alert">{problem}</p>
	{/if}
</li>
