<script lang="ts">
	import { BookAudio } from '@lucide/svelte';

	/** `progress`: 0 to 1, shown as a bar along the bottom edge (download, M4B, volumes). */
	let {
		url,
		size = 'md',
		progress = null
	}: { url: string | null; size?: 'sm' | 'md' | 'lg'; progress?: number | null } = $props();

	const sizes = { sm: 'size-10', md: 'size-16', lg: 'size-28' } as const;
	let failed = $state(false);
</script>

<div class={[sizes[size], 'relative shrink-0']}>
	{#if url && !failed}
		<img
			src={url}
			alt=""
			loading="lazy"
			referrerpolicy="no-referrer"
			onerror={() => (failed = true)}
			class="size-full rounded-md border border-border object-cover"
		/>
	{:else}
		<div
			class="grid size-full place-items-center rounded-md border border-border bg-surface-sunken text-fg-muted"
			aria-hidden="true"
		>
			<BookAudio class="size-1/2" />
		</div>
	{/if}
	{#if progress !== null}
		<div
			class="absolute inset-x-0.5 bottom-0.5 h-1 overflow-hidden rounded-full bg-surface/80"
			aria-hidden="true"
		>
			<div
				class="h-full bg-info"
				style:width={`${Math.round(Math.min(1, Math.max(0, progress)) * 100)}%`}
			></div>
		</div>
	{/if}
</div>
