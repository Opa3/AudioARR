<script lang="ts">
	import { wishTitle, type Wish } from '#lib/api/wishes.ts';
	import LanguageBadge from '#lib/components/LanguageBadge.svelte';
	import { formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import ListenButton from '#lib/portal/ListenButton.svelte';
	import { portalState, volumeWords, wishAsks } from '#lib/portal/state.ts';
	import StateWord from '#lib/portal/StateWord.svelte';
	import Cover from '#lib/wishes/Cover.svelte';
	import { barFraction } from '#lib/wishes/progress.ts';
	import { ownActions, requestHref } from './requests';
	import WithdrawButton from './WithdrawButton.svelte';

	/**
	 * One own request in the request app: what it is, where it stands in one word (AP-190), the
	 * way to the book in Audiobookshelf once it is ready (AP-191) and withdrawing while it waits,
	 * at once with "Rückgängig" in the toast. The title opens the book (a sheet over the list on
	 * phones); a whole series opens the request's own page.
	 */
	let { wish, onchange }: { wish: Wish; onchange: (wish: Wish) => void } = $props();

	let title = $state<HTMLAnchorElement | null>(null);

	const progress = $derived(wish.progress ?? null);
	const standing = $derived(
		portalState({ status: wish.status, progress, asksYou: wishAsks(wish) }, i18n.locale)
	);
	const cover = $derived(
		wish.book?.cover_url ?? wish.volumes.find((volume) => volume.book?.cover_url)?.book?.cover_url
	);
	const byline = $derived(
		[
			wish.book?.authors.map((author) => author.name).join(', '),
			wish.series ? t('wish.volumes', { count: wish.volumes.length }) : null
		].filter(Boolean)
	);
	const own = $derived(ownActions(wish));
	/** A list says only what is unusual: not found yet, slow, or an admin looks at it. */
	const hint = $derived(
		standing?.hint && standing.state !== 'ready' && standing.hint !== 'portal.hint.onTheWay'
			? standing.hint
			: null
	);
	/** Ready, or a series with volumes ready while others are still on their way. */
	const listenUrl = $derived(progress?.library_url ?? null);
</script>

<li class="flex gap-3.5 px-4 py-3.5">
	<Cover url={cover ?? null} progress={progress ? barFraction(progress) : null} />
	<div class="grid min-w-0 flex-1 content-start justify-items-start gap-1">
		<a
			bind:this={title}
			href={requestHref(wish)}
			class="min-w-0 text-base leading-snug font-semibold hover:underline"
		>
			{#if wish.series}<span class="text-fg-muted">{t('wish.seriesPrefix')}</span>{/if}
			{wishTitle(wish)}
		</a>
		<p class="flex flex-wrap items-center gap-x-1.5 text-sm text-fg-muted">
			<LanguageBadge language={wish.language} />
			{byline.join(' · ')}
		</p>
		{#if standing}<StateWord {standing} />{/if}
		{#if hint}<p class="text-sm text-fg-muted">{t(hint)}</p>{/if}
		{#if progress?.volumes}<p class="text-sm">{volumeWords(progress.volumes, t)}</p>{/if}
		{#if listenUrl}
			<div class="pt-1"><ListenButton href={listenUrl} title={wishTitle(wish)} small /></div>
		{/if}
		<p class="text-xs text-fg-faint">
			{t('portal.requested', { when: formatRelative(wish.created_at, i18n.locale) })}
		</p>
		<WithdrawButton wish={own} {onchange} focusAfter={() => (title?.isConnected ? title : null)} />
	</div>
</li>
