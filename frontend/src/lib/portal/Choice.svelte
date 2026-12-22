<script lang="ts" generics="T extends string">
	/**
	 * A few choices side by side, one of them taken (the prototype's segmented control): for the
	 * settings of the request app's profile. A radio group named by the heading above it
	 * (`labelledby`), built from native radio buttons drawn as segments, as in "Sprache und Fassung
	 * wählen": Tab reaches the taken choice, the arrow keys move and choose, wrapping at the ends.
	 * With `stack` the choices stand below each other on phones, for labels that need the width.
	 */
	let {
		labelledby,
		value,
		options,
		onchange,
		disabled = false,
		stack = false
	}: {
		labelledby: string;
		/** `null`: not known yet, nothing is taken. */
		value: T | null;
		options: readonly { value: T; label: string }[];
		onchange: (value: T) => void;
		disabled?: boolean;
		stack?: boolean;
	} = $props();

	const name = $props.id();
</script>

<div
	class={[
		'grid auto-cols-fr grid-flow-col gap-0.5 rounded-panel border border-border bg-surface-raised p-[3px]',
		stack && 'max-desktop:grid-flow-row'
	]}
	role="radiogroup"
	aria-labelledby={labelledby}
>
	{#each options as option (option.value)}
		<label
			class={[
				'grid min-h-button-sm min-w-0 place-items-center rounded-[0.5rem] px-1.5 text-center text-sm font-semibold text-fg-muted has-checked:bg-accent has-checked:text-accent-fg has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-accent',
				disabled
					? 'cursor-default'
					: 'cursor-pointer hover:text-fg has-checked:hover:text-accent-fg'
			]}
		>
			<input
				type="radio"
				{name}
				value={option.value}
				checked={value === option.value}
				{disabled}
				onchange={() => onchange(option.value)}
				class="sr-only"
			/>
			{option.label}
		</label>
	{/each}
</div>
