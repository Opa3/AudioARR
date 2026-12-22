<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import { ExternalLink } from '@lucide/svelte';

	/**
	 * "Jetzt hören": the way from a book that is ready to it in Audiobookshelf, with the sentence
	 * that says where it leads (docs/oberflaeche.md#request-app-nutzer). Paper on ink, so it is
	 * the light button of its place, on a stage as on the plain ground. `small` for lists, `wide`
	 * for the main action of a stage: as wide as its place on phones, like "Anfragen", with the
	 * sentence below.
	 */
	let {
		href,
		title = null,
		small = false,
		wide = false
	}: {
		href: string;
		/** The book, so that the link names it for screen readers. */
		title?: string | null;
		small?: boolean;
		/** The full width below 640px; from there beside its sentence again. */
		wide?: boolean;
	} = $props();
</script>

<span
	class={[
		'flex-wrap items-center',
		wide ? 'flex w-full sm:inline-flex sm:w-auto' : 'inline-flex',
		small ? 'gap-x-3 gap-y-1' : 'gap-x-4 gap-y-1.5'
	]}
>
	<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -- Audiobookshelf -->
	<a
		{href}
		target="_blank"
		rel="external noopener noreferrer"
		aria-label={title ? t('portal.listenTo', { title }) : undefined}
		class={[
			'inline-flex shrink-0 items-center justify-center gap-2 rounded-button bg-accent font-bold text-accent-fg hover:bg-accent/90',
			small ? 'h-button-sm px-4 text-[0.9375rem]' : 'h-button px-7 text-[1.0625rem]',
			wide && 'w-full sm:w-auto'
		]}
	>
		{t('portal.listen')}
		<ExternalLink class={small ? 'size-4' : 'size-4.5'} aria-hidden="true" />
	</a>
	<span class={['text-fg-muted', small ? 'text-xs' : 'text-sm']}>{t('portal.hint.ready')}</span>
</span>
