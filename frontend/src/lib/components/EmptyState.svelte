<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import type { Component } from 'svelte';

	let {
		icon: Icon,
		text,
		milestone
	}: { icon: Component<{ class?: string }>; text: string; milestone?: string } = $props();
</script>

<div
	class="grid justify-items-center gap-2 rounded-lg border border-dashed border-border bg-surface-raised px-6 py-16 text-center text-fg-muted"
>
	<Icon class="size-10" />
	<p class="max-w-md text-fg">{text}</p>
	{#if milestone}
		<p class="text-sm">{t('common.comingWith', { milestone })}</p>
	{/if}
</div>
