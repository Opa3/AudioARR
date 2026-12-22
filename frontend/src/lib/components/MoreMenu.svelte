<script lang="ts">
	import { Ellipsis } from '@lucide/svelte';
	import type { Snippet } from 'svelte';

	/**
	 * A quiet "more" button with a small panel of further actions below it. The entries get a
	 * function that closes the panel. `roomy`: a larger button for touch.
	 */
	let {
		label,
		roomy = false,
		children
	}: { label: string; roomy?: boolean; children: Snippet<[() => void]> } = $props();

	let open = $state(false);
	let root = $state<HTMLDivElement | null>(null);
	let button = $state<HTMLButtonElement | null>(null);
	const panelId = $props.id();

	// Listening only while open: a list has one of these per row.
	$effect(() => {
		if (!open) return;
		const away = (event: MouseEvent): void => {
			if (root && !root.contains(event.target as Node)) open = false;
		};
		const keys = (event: KeyboardEvent): void => {
			if (event.key !== 'Escape') return;
			open = false;
			button?.focus();
		};
		window.addEventListener('click', away);
		window.addEventListener('keydown', keys);
		return () => {
			window.removeEventListener('click', away);
			window.removeEventListener('keydown', keys);
		};
	});
</script>

<div bind:this={root} class="relative">
	<button
		bind:this={button}
		type="button"
		onclick={() => (open = !open)}
		aria-expanded={open}
		aria-controls={open ? panelId : undefined}
		aria-label={label}
		title={label}
		class={[
			'grid place-items-center rounded-[5px] text-fg-muted hover:bg-surface-hover hover:text-fg aria-expanded:bg-surface-hover aria-expanded:text-fg',
			roomy ? 'size-9' : 'size-7.5'
		]}
	>
		<Ellipsis class="size-[1.0625rem]" aria-hidden="true" />
	</button>
	{#if open}
		<div
			id={panelId}
			class="absolute top-full right-0 z-10 mt-1 grid w-60 gap-0.5 rounded-lg border border-border bg-surface-raised p-1.5 text-left shadow-lg"
		>
			{@render children(() => (open = false))}
		</div>
	{/if}
</div>
