<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import { ExternalLink } from '@lucide/svelte';

	/** "In Audiobookshelf lesen": the way from a finished e-book to its page there. */
	let {
		href,
		title,
		class: look = 'h-button-sm px-4 text-[0.9375rem]'
	}: {
		href: string;
		/** The book, so that the link names it for screen readers. */
		title: string;
		class?: string;
	} = $props();
</script>

<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -- Audiobookshelf -->
<a
	{href}
	target="_blank"
	rel="external noopener noreferrer"
	aria-label={t('ebooks.readTitle', { title })}
	class={[
		'inline-flex shrink-0 items-center justify-center gap-2 rounded-button bg-accent font-bold text-accent-fg hover:bg-accent/90',
		look
	]}
>
	{t('ebooks.read')}
	<ExternalLink class="size-4" aria-hidden="true" />
</a>
