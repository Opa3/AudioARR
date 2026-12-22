<script lang="ts">
	import type { Language } from '#lib/api/catalog.ts';
	import { t } from '#lib/i18n/index.svelte.ts';

	let {
		language,
		expected = null
	}: {
		/** `null`: the language is not known. */
		language: Language | null | undefined;
		/** The wanted language: a different one is marked as a warning. */
		expected?: Language | null;
	} = $props();

	const name = $derived(language ? t(`settings.language.${language}`) : t('languageBadge.unknown'));
	const mismatch = $derived(!!language && !!expected && language !== expected);
	const description = $derived(
		mismatch && expected
			? t('languageBadge.mismatch', {
					language: name,
					expected: t(`settings.language.${expected}`)
				})
			: name
	);
</script>

<span
	title={description}
	class={[
		'inline-flex shrink-0 items-center rounded-sm border px-1.5 align-middle text-[0.6875rem] leading-[1.125rem] font-bold tracking-wider',
		language === null || language === undefined
			? 'border-dashed border-border-strong text-fg-muted'
			: mismatch
				? 'border-warn text-warn'
				: 'border-border-strong text-fg-muted'
	]}
	><span aria-hidden="true">{language ? language.toUpperCase() : '?'}</span><span class="sr-only"
		>{description}</span
	></span
>
