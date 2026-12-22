<script lang="ts">
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { t } from '#lib/i18n/index.svelte.ts';
	import ListDetail from '#lib/lists/ListDetail.svelte';
	import { ArrowLeft } from '@lucide/svelte';

	const id = $derived(Number(page.params.id));
</script>

<p class="mb-2" data-page="detail">
	<a
		href={resolve('/app/profile/lists')}
		class="inline-flex items-center gap-1 text-sm text-fg-muted hover:text-fg"
	>
		<ArrowLeft class="size-4" aria-hidden="true" />
		{t('lists.ownTitle')}
	</a>
</p>
{#key id}
	<ListDetail {id} area="app" />
{/key}
