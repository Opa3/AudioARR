<script lang="ts">
	let {
		label,
		value,
		hint
	}: {
		label: string;
		/** `null` while it is loading or not known: shown as a dash. */
		value: string | null;
		hint?: string;
	} = $props();
</script>

<div class="grid content-start gap-1 rounded-lg border border-border bg-surface-raised px-4 py-3">
	<span class="text-sm text-fg-muted">{label}</span>
	<span class="text-2xl font-semibold">{value ?? '–'}</span>
	{#if hint}
		<span class="text-xs text-fg-muted">{hint}</span>
	{/if}
</div>
