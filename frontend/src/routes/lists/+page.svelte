<script lang="ts">
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { t } from '#lib/i18n/index.svelte.ts';
	import ListsOverview from '#lib/lists/ListsOverview.svelte';
</script>

<svelte:head>
	<title>{t('lists.title')} · AudioARR</title>
</svelte:head>

<PageHeader title={t('lists.title')} />
<p class="mb-4 max-w-3xl text-fg-muted">{t('lists.help')}</p>
<ListsOverview area="admin" />
