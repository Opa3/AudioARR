<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import { CircleAlert, LoaderCircle, Pause, Play } from '@lucide/svelte';
	import { clock, samples } from './sample.svelte.ts';

	/**
	 * "Hörprobe": plays the sample of an edition, to hear the narrator before requesting. All
	 * buttons share one player (`sample.svelte.ts`), so only one sample plays at a time, and it
	 * stops when its button leaves the page.
	 */
	let {
		asin,
		title,
		cover = false
	}: {
		asin: string;
		/** Named for screen readers where several buttons stand in a list. */
		title?: string;
		/**
		 * On a ground in the colour of a cover: a quiet button as large as "Für später merken"
		 * next to it, with the time played. Otherwise small, for a line of a list.
		 */
		cover?: boolean;
	} = $props();

	const current = $derived(samples.stateOf(asin));
	const busy = $derived(current === 'loading' || current === 'playing');
	/** Started and not played to its end: the button shows how far it is. */
	const open = $derived(busy || (current === 'paused' && samples.position > 0));
	const position = $derived(open ? samples.position : 0);
	const duration = $derived(open ? samples.duration : 0);
	const share = $derived(duration > 0 ? Math.min(1, position / duration) : 0);
	const label = $derived(
		busy
			? t('discover.sample.pause')
			: title
				? t('discover.sample.playOf', { title })
				: t('discover.sample.play')
	);

	$effect(() => {
		const mine = asin;
		return () => samples.stop(mine);
	});
</script>

<button
	type="button"
	onclick={() => samples.toggle(asin)}
	aria-label={label}
	title={current === 'failed' ? t('discover.sample.failed') : label}
	class={[
		'relative inline-flex shrink-0 items-center justify-center overflow-hidden',
		cover
			? 'h-button gap-2 rounded-button border border-scrim-fg/30 px-4.5 font-semibold text-scrim-fg hover:border-scrim-fg/60'
			: 'h-8 min-w-8 gap-1.5 rounded-md border border-border px-2 text-sm font-semibold hover:border-border-strong sm:px-2.5'
	]}
>
	{#if current === 'loading'}
		<LoaderCircle
			class={[
				cover ? 'size-4.5' : 'size-3.5',
				'animate-spin [animation-duration:var(--motion-spin)]'
			]}
			aria-hidden="true"
		/>
	{:else if current === 'playing'}
		<Pause class={cover ? 'size-4.5' : 'size-3.5'} fill="currentColor" aria-hidden="true" />
	{:else if current === 'failed' && !cover}
		<!-- The request app shows no red: the sign and the sentence say it. -->
		<CircleAlert class="size-3.5" aria-hidden="true" />
	{:else}
		<Play class={cover ? 'size-4.5' : 'size-3.5'} fill="currentColor" aria-hidden="true" />
	{/if}
	{#if cover}
		<!-- Both texts take the same place, so the button keeps its width when the sample starts. -->
		<span class="grid justify-items-start">
			<span class={['col-start-1 row-start-1', open && 'invisible']}>
				{t('discover.sample.label')}
			</span>
			<span class={['col-start-1 row-start-1 tabular-nums', !open && 'invisible']}>
				{clock(position)}<span class={[duration === 0 && 'invisible']}
					>{` / ${clock(duration)}`}</span
				>
			</span>
		</span>
	{:else}
		<span class="max-sm:hidden">{t('discover.sample.label')}</span>
	{/if}
	{#if open}
		<span
			class={[
				'absolute inset-x-0 bottom-0 origin-left',
				cover ? 'h-0.75 bg-scrim-fg/85' : 'h-0.5 bg-fg'
			]}
			style:transform="scaleX({share})"
		></span>
	{/if}
</button>
{#if current === 'failed'}
	<!-- On the cover below the button, so the buttons after this one stay where they are. -->
	<span class={cover ? 'text-sm font-semibold' : 'sr-only'} role="alert">
		{t('discover.sample.failed')}
	</span>
{/if}
