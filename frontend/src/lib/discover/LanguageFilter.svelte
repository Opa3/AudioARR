<script lang="ts">
	import type { Language } from '#lib/api/catalog.ts';
	import { t } from '#lib/i18n/index.svelte.ts';

	/** "Only German" or "only English" for every row and list of a page (AP-176). */
	let { value, onchange }: { value: Language; onchange: (language: Language) => void } = $props();

	const choices: Language[] = ['de', 'en'];
</script>

<div
	role="radiogroup"
	aria-label={t('discover.language')}
	data-tour="language"
	class="inline-flex rounded-md border border-border p-[0.1875rem] text-[0.8125rem]"
>
	{#each choices as choice (choice)}
		<button
			type="button"
			role="radio"
			aria-checked={value === choice}
			onclick={() => onchange(choice)}
			title={t(`discover.only.${choice}`)}
			class={[
				'rounded-sm px-2.5 py-1 font-bold tracking-wide uppercase',
				value === choice ? 'bg-surface-hover text-fg' : 'text-fg-faint hover:text-fg'
			]}
		>
			<span aria-hidden="true">{choice}</span>
			<span class="sr-only">{t(`discover.only.${choice}`)}</span>
		</button>
	{/each}
</div>
