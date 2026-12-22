<script lang="ts">
	import { resolve } from '$app/paths';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { ArrowLeft } from '@lucide/svelte';

	/**
	 * Back to where the user came from, else to the start of the request app. `cover`: it stands
	 * on a ground in the colour of a cover.
	 */
	let { cover = false }: { cover?: boolean } = $props();
</script>

<p class={cover ? '' : 'mb-3'}>
	<a
		href={resolve('/app')}
		onclick={(event) => {
			if (history.length > 1) {
				event.preventDefault();
				history.back();
			}
		}}
		class={[
			'inline-flex items-center gap-1.5 text-sm',
			cover ? 'font-semibold text-scrim-fg/80 hover:text-scrim-fg' : 'text-fg-muted hover:text-fg'
		]}
	>
		<ArrowLeft class="size-4" aria-hidden="true" />
		{t('common.back')}
	</a>
</p>
