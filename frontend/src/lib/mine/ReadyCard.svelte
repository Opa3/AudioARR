<script lang="ts">
	import { wishTitle, type Wish } from '#lib/api/wishes.ts';
	import { requestHref } from '#lib/app/requests.ts';
	import { coverTint } from '#lib/discover/tint.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { BookAudio, ExternalLink } from '@lucide/svelte';
	import { arrivalLine } from './arrival.ts';

	/**
	 * A request that is ready to listen, in "Bereit zum Hören" (prototype-spec §8): a card in the
	 * colour of its cover, the cover and the title (they open the book; a whole series its
	 * request's page), under the title since when it is here ("Seit gestern da", `arrivalLine`)
	 * where AudioARR knows when it arrived (`fulfilled_at`), and the light "Jetzt hören" into
	 * Audiobookshelf. "Freischalten" has no place here: the server never locks the person's own
	 * requested books (`locked_books` in `core/library/unlocks.py`), so the own account in
	 * Audiobookshelf shows every one of them.
	 */
	let {
		wish,
		now
	}: {
		wish: Wish;
		/** When the page made its groups, in milliseconds: "heute" and "gestern" count from here. */
		now: number;
	} = $props();

	let tint = $state<string | null>(null);
	let failed = $state(false);

	const title = $derived(wishTitle(wish));
	const href = $derived(requestHref(wish));
	const cover = $derived(
		wish.book?.cover_url ??
			wish.volumes.find((volume) => volume.book?.cover_url)?.book?.cover_url ??
			null
	);
	const listenUrl = $derived(wish.progress?.library_url ?? null);
	const arrived = $derived(
		arrivalLine(wish.fulfilled_at, now, { locale: i18n.locale, translate: t })
	);

	$effect(() => {
		const url = cover;
		let current = true;
		tint = null;
		void coverTint(url).then((found) => {
			if (current) tint = found;
		});
		return () => {
			current = false;
		};
	});

	/** The light "Jetzt hören": it gives under the finger (`MOTION.press`), as the book's. */
	const light =
		'relative col-span-full inline-flex h-button items-center justify-center gap-2 rounded-button bg-accent px-6 font-bold text-accent-fg [transition:scale_var(--motion-press)_var(--motion-ease-answer),background-color_var(--motion-done)_var(--motion-ease-standard),color_var(--motion-done)_var(--motion-ease-standard)] hover:bg-[color-mix(in_srgb,var(--accent)_88%,var(--accent-fg))] active:scale-[.97] [@media(hover:hover)]:[transition-duration:var(--motion-press),var(--motion-hover),var(--motion-hover)] desktop:col-span-1 desktop:col-start-2 desktop:justify-self-start';
</script>

<article
	data-book-card
	class="on-cover grid grid-cols-[5.75rem_minmax(0,1fr)] items-center gap-3.5 rounded-card bg-stage p-4 text-fg desktop:grid-cols-[8.75rem_minmax(0,1fr)] desktop:gap-5 desktop:p-5"
	style:background-color={tint}
>
	<!-- The cover opens the book too; the title's link is the one for keyboard and screen readers. -->
	<a
		{href}
		tabindex="-1"
		aria-hidden="true"
		class="block aspect-square overflow-hidden rounded-cover"
	>
		{#if cover && !failed}
			<img
				src={cover}
				alt=""
				loading="lazy"
				referrerpolicy="no-referrer"
				onerror={() => (failed = true)}
				class="size-full object-cover"
			/>
		{:else}
			<span class="grid size-full place-items-center bg-scrim-fg/10 text-on-stage">
				<BookAudio class="size-1/3" />
			</span>
		{/if}
	</a>
	<div class="min-w-0">
		<h3 class="title-book">
			<a {href} class="hover:underline">
				{#if wish.series}<span class="text-on-stage">{t('wish.seriesPrefix')}</span>{/if}
				{title}
			</a>
		</h3>
		{#if arrived}<p class="mt-1 text-sm text-on-stage">{arrived}</p>{/if}
	</div>

	{#if listenUrl}
		<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -- Audiobookshelf -->
		<a
			href={listenUrl}
			target="_blank"
			rel="external noopener noreferrer"
			aria-label={t('portal.listenTo', { title })}
			class={light}
		>
			{t('portal.listen')}
			<ExternalLink class="size-4.5" aria-hidden="true" />
		</a>
	{/if}
</article>
