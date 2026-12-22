<script lang="ts">
	import type { Wish } from '#lib/api/wishes.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { optionLabels } from './options';

	/**
	 * What the person asking chose with the request: the rules the search follows (version,
	 * narrator, language) and the note for whoever approves it. `compact`: one line each, for
	 * lists.
	 */
	let { wish, compact = false }: { wish: Wish; compact?: boolean } = $props();

	const labels = $derived(optionLabels(wish, t));
</script>

{#if compact}
	{#if labels.length > 0}
		<p class="mt-0.5 line-clamp-2 text-[0.8125rem] text-fg-muted">{labels.join(' · ')}</p>
	{/if}
	{#if wish.note}
		<p class="mt-0.5 line-clamp-2 text-[0.8125rem]" title={wish.note}>
			<span class="text-fg-muted">{t('wish.options.note')}:</span>
			{wish.note}
		</p>
	{/if}
{:else if labels.length > 0 || wish.note}
	<dl class="grid gap-1 text-sm">
		{#if labels.length > 0}
			<div class="flex flex-wrap gap-x-2">
				<dt class="text-fg-muted">{t('wish.options.label')}</dt>
				<dd class="font-medium">{labels.join(' · ')}</dd>
			</div>
		{/if}
		{#if wish.note}
			<div class="flex flex-wrap gap-x-2">
				<dt class="text-fg-muted">{t('wish.options.note')}</dt>
				<dd class="min-w-0 break-words whitespace-pre-line">{wish.note}</dd>
			</div>
		{/if}
	</dl>
{/if}
