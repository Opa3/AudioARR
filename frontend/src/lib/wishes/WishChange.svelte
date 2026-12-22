<script lang="ts">
	import { releaseYear } from '#lib/format.ts';
	import { searchCatalog, type CatalogHit, type Language } from '#lib/api/catalog.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import {
		changeWish,
		getWishChoices,
		type Edition,
		type Wish,
		type WishChange,
		type WishChoices,
		type WishVersion
	} from '#lib/api/wishes.ts';
	import LanguageBadge from '#lib/components/LanguageBadge.svelte';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { Search } from '@lucide/svelte';
	import { kindLabel } from './labels';

	/**
	 * Change a wish before approval (AP-181): the edition, the quality profile, the version and
	 * narrator the person asked for, or the book itself, for example the same work in the other
	 * language from the catalog search.
	 */
	let { wish, onchange }: { wish: Wish; onchange: (wish: Wish) => void } = $props();

	let choices = $state<WishChoices | null>(null);
	let busy = $state(false);
	let problem = $state<string | null>(null);
	let saved = $state(false);

	const isBook = $derived(wish.series === null);
	const other = (language: Language): Language => (language === 'de' ? 'en' : 'de');
	let query = $state('');
	let language = $state<Language>('en');
	let hits = $state<CatalogHit[] | null>(null);
	let searching = $state(false);

	async function loadChoices(): Promise<void> {
		try {
			choices = await getWishChoices(wish.id);
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	$effect(() => {
		void wish.id;
		void wish.book?.id;
		void loadChoices();
	});

	$effect(() => {
		query = wish.book
			? [wish.book.title, wish.book.authors[0]?.name].filter(Boolean).join(' ')
			: '';
		language = other(wish.language);
		hits = null;
	});

	function editionText(edition: Edition): string {
		return [
			edition.title,
			t(kindLabel[edition.kind]),
			edition.abridged === true
				? t('edition.abridged')
				: edition.abridged === false
					? t('edition.unabridged')
					: null,
			edition.narrators.length > 0 ? edition.narrators.join(', ') : null,
			releaseYear(edition.release_date),
			t(`settings.language.${edition.language}`)
		]
			.filter(Boolean)
			.join(' · ');
	}

	const defaultProfile = $derived(choices?.quality_profiles.find((profile) => profile.is_default));

	async function apply(change: WishChange): Promise<void> {
		busy = true;
		problem = null;
		saved = false;
		try {
			const updated = await changeWish(wish.id, change);
			saved = true;
			hits = null;
			onchange(updated);
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	function pickEdition(event: Event): void {
		const value = (event.currentTarget as HTMLSelectElement).value;
		void apply({ edition_id: value === '' ? null : Number(value) });
	}

	function pickProfile(event: Event): void {
		const value = (event.currentTarget as HTMLSelectElement).value;
		void apply({ quality_profile_id: value === '' ? null : Number(value) });
	}

	function pickVersion(event: Event): void {
		const value = (event.currentTarget as HTMLSelectElement).value;
		void apply({ wanted_version: value === '' ? null : (value as WishVersion) });
	}

	function pickNarrator(event: Event): void {
		const value = (event.currentTarget as HTMLSelectElement).value;
		void apply({ wanted_narrator: value === '' ? null : value });
	}

	/** Narrators of the editions, and the wished one even if no edition names it. */
	const narrators = $derived(
		[
			...(choices?.editions.flatMap((edition) => edition.narrators) ?? []),
			...(wish.wanted_narrator ? [wish.wanted_narrator] : [])
		].filter((name, index, names) => names.indexOf(name) === index)
	);

	async function search(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		if (query.trim().length < 2) return;
		searching = true;
		problem = null;
		try {
			hits = await searchCatalog(query.trim(), language);
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			searching = false;
		}
	}

	function taken(hit: CatalogHit): string | null {
		if (hit.owned) return t('catalog.owned');
		if (hit.wish && hit.wish.id !== wish.id) return t('wish.change.wished');
		return null;
	}

	const inputClass = 'min-w-0 rounded-md border border-border bg-surface px-2 py-1 text-sm';
</script>

<section
	class="grid gap-3 rounded-lg border border-warn bg-surface-raised p-4"
	aria-labelledby="wish-change-title"
>
	<div class="grid gap-1">
		<h2 id="wish-change-title" class="font-semibold">{t('wish.change.title')}</h2>
		<p class="text-sm text-fg-muted">{t('wish.change.help')}</p>
	</div>

	{#if choices}
		<div class="grid gap-3 sm:grid-cols-2">
			{#if isBook}
				<label class="grid min-w-0 gap-1 text-sm">
					{t('wish.change.edition')}
					<select
						value={wish.edition_id === null ? '' : String(wish.edition_id)}
						onchange={pickEdition}
						disabled={busy}
						class={inputClass}
					>
						<option value="">{t('wish.change.anyEdition')}</option>
						{#each choices.editions as edition (edition.id)}
							<option value={String(edition.id)}>{editionText(edition)}</option>
						{/each}
					</select>
				</label>
			{/if}
			<label class="grid min-w-0 gap-1 text-sm">
				{t('wish.change.profile')}
				<select
					value={wish.quality_profile_id === null ? '' : String(wish.quality_profile_id)}
					onchange={pickProfile}
					disabled={busy}
					class={inputClass}
				>
					<option value="">
						{defaultProfile
							? t('wish.change.defaultProfileNamed', { name: defaultProfile.name })
							: t('wish.change.defaultProfile')}
					</option>
					{#each choices.quality_profiles as profile (profile.id)}
						<option value={String(profile.id)}>{profile.name}</option>
					{/each}
				</select>
			</label>
			<label class="grid min-w-0 gap-1 text-sm">
				{t('wish.change.version')}
				<select
					value={wish.wanted_version ?? ''}
					onchange={pickVersion}
					disabled={busy}
					class={inputClass}
				>
					<option value="">{t('wish.change.noRule')}</option>
					<option value="unabridged">{t('wish.options.unabridged')}</option>
					<option value="abridged">{t('wish.options.abridged')}</option>
					<option value="any">{t('wish.options.any')}</option>
				</select>
			</label>
			{#if narrators.length > 0}
				<label class="grid min-w-0 gap-1 text-sm">
					{t('wish.change.narrator')}
					<select
						value={wish.wanted_narrator ?? ''}
						onchange={pickNarrator}
						disabled={busy}
						class={inputClass}
					>
						<option value="">{t('wish.change.noRule')}</option>
						{#each narrators as name (name)}
							<option value={name}>{name}</option>
						{/each}
					</select>
				</label>
			{/if}
		</div>
	{/if}

	{#if isBook}
		<form onsubmit={search} class="flex flex-wrap items-end gap-2" role="search">
			<label class="grid min-w-0 flex-1 basis-56 gap-1 text-sm">
				{t('wish.change.otherBook')}
				<input
					type="search"
					bind:value={query}
					minlength="2"
					maxlength="200"
					autocomplete="off"
					class={inputClass}
				/>
			</label>
			<label class="grid gap-1 text-sm">
				<span class="sr-only">{t('catalog.language')}</span>
				<select bind:value={language} class={inputClass}>
					<option value="de">{t('settings.language.de')}</option>
					<option value="en">{t('settings.language.en')}</option>
				</select>
			</label>
			<button
				type="submit"
				disabled={searching || query.trim().length < 2}
				class="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-1 text-sm hover:bg-surface-sunken disabled:opacity-50"
			>
				<Search class="size-4" aria-hidden="true" />
				{t('catalog.search')}
			</button>
		</form>
		{#if searching}
			<p class="text-sm text-fg-muted" aria-live="polite">{t('catalog.searching')}</p>
		{:else if hits}
			{#if hits.length === 0}
				<p class="text-sm text-fg-muted">{t('catalog.noHits', { query })}</p>
			{:else}
				<ul class="divide-y divide-border rounded-md border border-border" aria-live="polite">
					{#each hits as hit (hit.asin)}
						{@const blocked = taken(hit)}
						<li class="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2 text-sm">
							<span class="min-w-0 flex-1">
								<LanguageBadge language={hit.language} />
								<span class="font-medium">{hit.title}</span>
								<span class="text-fg-muted">
									{[
										hit.authors.join(', '),
										hit.kind ? t(kindLabel[hit.kind]) : null,
										hit.abridged === true ? t('edition.abridged') : null,
										releaseYear(hit.release_date)
									]
										.filter(Boolean)
										.join(' · ')}
								</span>
							</span>
							{#if blocked}
								<span class="text-fg-muted">{blocked}</span>
							{:else}
								<button
									type="button"
									disabled={busy}
									onclick={() => apply({ edition_asin: hit.asin })}
									class="rounded-md bg-accent px-2 py-1 text-xs font-medium text-accent-fg disabled:opacity-50"
								>
									{t('wish.change.take')}
								</button>
								<button
									type="button"
									disabled={busy}
									onclick={() => apply({ edition_asin: hit.asin, pin_edition: true })}
									class="rounded-md px-2 py-1 text-xs text-fg-muted hover:bg-surface-sunken hover:text-fg disabled:opacity-50"
								>
									{t('wish.change.takeEdition')}
								</button>
							{/if}
						</li>
					{/each}
				</ul>
			{/if}
		{/if}
	{/if}

	<p aria-live="polite" class="text-sm">
		{#if problem}
			<span class="text-danger" role="alert">{problem}</span>
		{:else if saved}
			<span class="text-ok">{t('wish.change.saved')}</span>
		{/if}
	</p>
</section>
