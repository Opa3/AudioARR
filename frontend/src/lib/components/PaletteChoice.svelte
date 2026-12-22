<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import { palettes, PALETTE_COLOURS, type Palette } from '#lib/palettes.ts';

	/**
	 * The colour themes (`palettes.ts`), one of them taken: a radio group named by the label above
	 * it (`labelledby`), built from native radio buttons, so Tab reaches the taken one and the arrow
	 * keys move and choose. Every theme shows its light and its dark variant side by side, because
	 * light or dark is chosen apart from it. `list` gives each theme a line with a name and a
	 * sentence (the profile), `chips` only the little picture, named by its title (the account menu).
	 */
	let {
		labelledby,
		value,
		onchange,
		variant = 'list'
	}: {
		labelledby: string;
		value: Palette;
		onchange: (value: Palette) => void;
		variant?: 'list' | 'chips';
	} = $props();

	const name = $props.id();
</script>

{#snippet preview(id: Palette, size: string)}
	<span
		class={['flex shrink-0 overflow-hidden rounded-md border border-border-strong', size]}
		aria-hidden="true"
	>
		{#each ['light', 'dark'] as const as scheme (scheme)}
			{@const colours = PALETTE_COLOURS[id][scheme]}
			<span class="grid flex-1 place-items-center" style:background-color={colours.surface}>
				<span class="flex items-center gap-[3px]">
					<span class="size-2 rounded-full" style:background-color={colours.accent}></span>
					<span class="h-[3px] w-2.5 rounded-full" style:background-color={colours.fg}></span>
				</span>
			</span>
		{/each}
	</span>
{/snippet}

{#if variant === 'chips'}
	<div class="grid grid-cols-4 gap-2" role="radiogroup" aria-labelledby={labelledby}>
		{#each palettes as id (id)}
			<label class="block cursor-pointer" title={t(`palette.${id}.name`)}>
				<input
					type="radio"
					{name}
					value={id}
					checked={value === id}
					aria-label={t(`palette.${id}.name`)}
					onchange={() => onchange(id)}
					class="peer sr-only"
				/>
				<span
					class="block rounded-md peer-checked:outline-2 peer-checked:outline-offset-2 peer-checked:outline-accent peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-accent"
				>
					{@render preview(id, 'h-8 w-full')}
				</span>
			</label>
		{/each}
	</div>
{:else}
	<div class="grid gap-2 min-[34rem]:grid-cols-2" role="radiogroup" aria-labelledby={labelledby}>
		{#each palettes as id (id)}
			<label
				class="flex min-h-button-sm cursor-pointer items-center gap-3 rounded-panel border border-border bg-surface-raised px-3 py-2.5 hover:border-border-strong has-checked:border-accent has-checked:bg-accent-soft has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-accent"
			>
				<input
					type="radio"
					{name}
					value={id}
					checked={value === id}
					onchange={() => onchange(id)}
					class="sr-only"
				/>
				{@render preview(id, 'h-9 w-16')}
				<span class="grid min-w-0 gap-0.5 leading-tight">
					<span class="text-sm font-semibold">{t(`palette.${id}.name`)}</span>
					<span class="text-[0.8125rem] text-fg-muted">{t(`palette.${id}.text`)}</span>
				</span>
			</label>
		{/each}
	</div>
{/if}
