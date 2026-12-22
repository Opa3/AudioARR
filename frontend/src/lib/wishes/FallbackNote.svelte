<script lang="ts">
	import type { Wish } from '#lib/api/wishes.ts';
	import { t } from '#lib/i18n/index.svelte.ts';

	/**
	 * What the fallback language means for a wish: the edition it takes without a hit, or the
	 * book that was wished before it took one. A suggestion that still waits is named in the
	 * status of the wish, next to its buttons.
	 */
	let { wish }: { wish: Wish } = $props();

	const languageName = (language: 'de' | 'en'): string =>
		t(language === 'de' ? 'settings.language.de' : 'settings.language.en');
</script>

{#if wish.preferred_book}
	<p class="text-sm text-fg-muted">
		{t('wish.fallback.took', {
			title: wish.preferred_book.title,
			language: languageName(wish.preferred_book.language)
		})}
	</p>
{:else if wish.fallback?.state === 'ready'}
	<p class="text-sm text-fg-muted">
		{t('wish.fallback.ready', {
			title: wish.fallback.book.title,
			language: languageName(wish.fallback.book.language)
		})}
	</p>
{/if}
