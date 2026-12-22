<script lang="ts">
	import { resolve } from '$app/paths';
	import type { LibraryBook } from '#lib/api/library.ts';
	import type { WishRef } from '#lib/api/catalog.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { createWish } from '#lib/api/wishes.ts';
	import LanguageBadge from '#lib/components/LanguageBadge.svelte';
	import LibraryLink from '#lib/components/LibraryLink.svelte';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Cover from '#lib/wishes/Cover.svelte';
	import StatusBadge from '#lib/wishes/StatusBadge.svelte';
	import { wishStatusLabel, wishStatusTone } from '#lib/wishes/labels.ts';
	import { Lock } from '@lucide/svelte';

	let {
		book,
		position = null,
		positionLocked = false,
		onunlock,
		authorLinks = true,
		note = null
	}: {
		book: LibraryBook;
		/** Volume number when shown in a series. */
		position?: string | null;
		/** The number was set by hand and is kept against Audible. */
		positionLocked?: boolean;
		/** Hand the number back to Audible. */
		onunlock?: () => void;
		authorLinks?: boolean;
		/** An extra line below the authors, for example the release date. */
		note?: string | null;
	} = $props();

	let busy = $state(false);
	let problem = $state<string | null>(null);
	/** The wish made here. ``book`` may be a plain object (series page), so it is kept apart. */
	let created = $state<WishRef | null>(null);
	const wishRef = $derived(created ?? book.wish);
	const bookState = $derived(created && book.state === 'missing' ? 'wished' : book.state);
	const upgradable = $derived(!created && book.upgradable === true);

	const primarySeries = $derived(book.series.find((series) => series.is_primary) ?? null);

	async function wish(upgrade = false): Promise<void> {
		busy = true;
		problem = null;
		try {
			const made = await createWish(
				upgrade ? { book_id: book.id, upgrade: true } : { book_id: book.id }
			);
			created = { id: made.id, status: made.status };
			// Lists that keep ``book`` in their state update their counters too.
			book.wish = created;
			if (upgrade) book.upgradable = false;
			else book.state = 'wished';
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}
</script>

<li class="flex flex-wrap gap-3 px-4 py-3 sm:flex-nowrap">
	<Cover url={book.cover_url} size="sm" />
	<div class="grid min-w-0 flex-1 content-start gap-0.5">
		<p class="font-medium">
			<LanguageBadge language={book.language} />
			{#if position}<span class="text-fg-muted">{position}.</span>{/if}
			{#if positionLocked && onunlock}
				<button
					type="button"
					onclick={onunlock}
					title={t('series.unlockPosition')}
					aria-label={t('series.unlockPosition')}
					class="inline-flex align-middle text-fg-muted hover:text-fg"
				>
					<Lock class="size-3.5" aria-hidden="true" />
				</button>
			{/if}
			{book.title}{#if book.subtitle}<span class="font-normal text-fg-muted">: {book.subtitle}</span
				>{/if}
		</p>
		<p class="text-sm text-fg-muted">
			{#each book.authors as author, index (author.id)}
				{#if index > 0},
				{/if}
				{#if authorLinks}
					<a
						href={resolve('/library/authors/[id]', { id: String(author.id) })}
						class="hover:text-fg hover:underline">{author.name}</a
					>
				{:else}
					{author.name}
				{/if}
			{/each}
			{#if primarySeries && !position}
				·
				<a
					href={resolve('/library/series/[id]', { id: String(primarySeries.id) })}
					class="hover:text-fg hover:underline"
				>
					{primarySeries.position
						? t('edition.seriesVolume', {
								series: primarySeries.name,
								position: primarySeries.position
							})
						: primarySeries.name}
				</a>
			{/if}
		</p>
		{#if note}<p class="text-sm text-fg-muted">{note}</p>{/if}
		{#if problem}<p class="text-sm text-danger" role="alert">{problem}</p>{/if}
	</div>
	<div class="flex w-full items-start justify-end empty:hidden sm:w-auto sm:shrink-0">
		{#if bookState === 'owned'}
			<div class="flex flex-wrap items-center justify-end gap-2">
				{#if book.library_url}<LibraryLink href={book.library_url} />{/if}
				<StatusBadge label={t('library.state.owned')} tone="ok" />
				{#if wishRef}
					<a
						href={resolve('/wishes/[id]', { id: String(wishRef.id) })}
						class="hover:underline"
						title={t('upgrade.wished')}
					>
						<StatusBadge
							label={`${t('upgrade.badge')}: ${t(wishStatusLabel[wishRef.status])}`}
							tone={wishStatusTone[wishRef.status]}
						/>
					</a>
				{:else if upgradable}
					<button
						type="button"
						onclick={() => wish(true)}
						disabled={busy}
						title={t('upgrade.help')}
						class="rounded-md border border-border px-2 py-1 text-xs hover:bg-surface-sunken disabled:opacity-50"
					>
						{t('upgrade.search')}
					</button>
				{/if}
			</div>
		{:else if wishRef}
			<a href={resolve('/wishes/[id]', { id: String(wishRef.id) })} class="hover:underline">
				<StatusBadge
					label={t(wishStatusLabel[wishRef.status])}
					tone={wishStatusTone[wishRef.status]}
				/>
			</a>
		{:else}
			<div class="flex items-center gap-2">
				<StatusBadge label={t('library.state.missing')} tone="muted" />
				<button
					type="button"
					onclick={() => wish()}
					disabled={busy}
					class="rounded-md border border-border px-2 py-1 text-xs hover:bg-surface-sunken disabled:opacity-50"
				>
					{t('catalog.wish')}
				</button>
			</div>
		{/if}
	</div>
</li>
