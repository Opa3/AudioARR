<script lang="ts">
	let {
		label,
		value,
		aside,
		hint
	}: {
		label: string;
		/** `null` while it is loading or not known: shown as a dash. */
		value: string | null;
		/** What the number is part of, beside it: "3,2 % von 4 TB". */
		aside?: string;
		hint?: string;
	} = $props();
</script>

<div class="grid content-start gap-1 rounded-lg border border-border bg-surface-raised px-4 py-3">
	<span class="text-sm text-fg-muted">{label}</span>
	{#if aside}
		<span class="flex flex-wrap items-baseline gap-x-2">
			<span class="text-2xl font-semibold">{value ?? '–'}</span>
			<span class="text-sm font-medium text-fg-muted">{aside}</span>
		</span>
	{:else}
		<span class="text-2xl font-semibold">{value ?? '–'}</span>
	{/if}
	{#if hint}
		<span class="text-xs text-fg-muted">{hint}</span>
	{/if}
</div>
