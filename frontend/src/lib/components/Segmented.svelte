<script lang="ts" generics="T extends string">
	/**
	 * A few choices side by side with one of them taken, under their label: for a setting with
	 * two or three values that should all be seen at a glance.
	 */
	let {
		label,
		value,
		options,
		onchange,
		disabled = false
	}: {
		label: string;
		/** `null`: not known yet, nothing is taken. */
		value: T | null;
		options: readonly { value: T; label: string }[];
		onchange: (value: T) => void;
		disabled?: boolean;
	} = $props();

	const labelId = $props.id();
</script>

<div class="grid gap-1.5">
	<span id={labelId} class="text-xs font-semibold text-fg-muted">{label}</span>
	<div
		class="flex gap-0.5 rounded-md border border-border p-0.5"
		role="group"
		aria-labelledby={labelId}
	>
		{#each options as option (option.value)}
			<button
				type="button"
				aria-pressed={value === option.value}
				{disabled}
				onclick={() => {
					if (value !== option.value) onchange(option.value);
				}}
				class="min-h-9 min-w-0 flex-1 truncate rounded-[5px] px-2 py-1 text-[0.8125rem] font-semibold text-fg-muted hover:text-fg disabled:cursor-default disabled:hover:text-fg-muted aria-pressed:bg-surface-hover aria-pressed:text-fg"
			>
				{option.label}
			</button>
		{/each}
	</div>
</div>
