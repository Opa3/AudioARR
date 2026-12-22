<script lang="ts">
	import type { CatalogHit, Language } from '#lib/api/catalog.ts';
	import { createShield } from '#lib/book/shield.ts';
	import { t, type MessageKey } from '#lib/i18n/index.svelte.ts';
	import CoverTile from './CoverTile.svelte';
	import { alsoSearchHref, type AlsoMode } from './search.ts';

	/**
	 * What the search on Entdecken found (prototype-spec §4.2): "{n} Treffer" over the same tiles
	 * as the rows, wrapping, and a quiet line to the search for series and people. Nothing found:
	 * the sentence that says so, "Meintest du „…“?" where the catalog knows a name close to it,
	 * the way back and three tips. Both headings take the focus after "Meintest du".
	 */
	let {
		query,
		hits,
		language,
		suggestion = null,
		onsuggest,
		onback
	}: {
		/** What was searched for, trimmed. */
		query: string;
		hits: CatalogHit[];
		language: Language | null;
		/**
		 * "Meintest du „{Titel}“?": a known title, author or series close to the query, once the
		 * catalog names one (`lib/discover/suggestions.ts`); null shows no such button.
		 */
		suggestion?: string | null;
		/** The person took the suggestion. */
		onsuggest?: (title: string) => void;
		/** "Zurück zu „Entdecken“": the search closes. */
		onback: () => void;
	} = $props();

	const also: readonly { mode: AlsoMode; label: MessageKey }[] = [
		{ mode: 'series', label: 'portal.search.series' },
		{ mode: 'authors', label: 'portal.search.authors' },
		{ mode: 'narrators', label: 'portal.search.narrators' }
	];

	/** Between the kinds: a dot for the eye, nothing for screen readers (the links are enough). */
	const between = ' · ';

	// "Meintest du" comes after the rest, once the catalog answered, and takes the place of
	// "Zurück", which moves on: for a moment a tap on it is one aimed at "Zurück" (as `tapShield`
	// guards the book). A button that is there from the start, or a key, always counts.
	const late = createShield();
	let before: string | null | undefined;
	$effect(() => {
		const now = suggestion;
		if (now && before === null) late.shield();
		before = now;
	});

	function suggest(event: MouseEvent, title: string): void {
		if (late.blocks({ inLayer: false, onToast: false, detail: event.detail })) return;
		onsuggest?.(title);
	}

	const sectionHead =
		'mt-7.5 mb-3 flex items-baseline justify-between gap-3 desktop:mt-10 desktop:mb-3.5';
	const button = 'inline-flex min-h-button-sm items-center rounded-button px-4 font-bold';
</script>

{#if hits.length > 0}
	<section aria-labelledby="search-hits">
		<div class={sectionHead}>
			<h2 id="search-hits" tabindex="-1" class="title-section focus:outline-none">
				{hits.length === 1
					? t('portal.search.hitsOne')
					: t('portal.search.hits', { count: hits.length })}
			</h2>
		</div>
		<div class="flex flex-wrap items-start gap-x-3.5 gap-y-4.5">
			{#each hits as hit (hit.asin)}
				<CoverTile {hit} />
			{/each}
		</div>
		<p class="mt-7 text-sm text-fg-muted">
			{t('portal.search.also')}
			{#each also as item, index (item.mode)}
				{#if index > 0}<span aria-hidden="true">{between}</span>{/if}
				<a href={alsoSearchHref(item.mode, query, language)} class="link">{t(item.label)}</a>
			{/each}
		</p>
	</section>
{:else}
	<section class="mt-7" aria-labelledby="search-none">
		<h2 id="search-none" tabindex="-1" class="text-xl font-bold focus:outline-none">
			{t('portal.search.none', { query })}
		</h2>
		<div class="mt-4 flex flex-wrap gap-2">
			{#if suggestion && onsuggest}
				<button
					type="button"
					onclick={(event) => suggest(event, suggestion)}
					class={[button, 'bg-accent text-accent-fg hover:bg-accent/88']}
				>
					{t('portal.search.didYouMean', { title: suggestion })}
				</button>
			{/if}
			<button
				type="button"
				onclick={onback}
				class={[button, 'border border-border text-fg hover:border-fg/60']}
			>
				{t('portal.search.back')}
			</button>
		</div>
		<ul class="mt-4.5 grid list-disc gap-1.5 pl-4.5 text-fg-muted">
			<li>{t('portal.search.tipSpelling')}</li>
			<li>{t('portal.search.tipAuthor')}</li>
			<li>{t('portal.search.tipEnglish')}</li>
		</ul>
	</section>
{/if}
