<script lang="ts">
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Watchlist from '#lib/watchlist/Watchlist.svelte';
</script>

<!-- The watchlist and the followed series of the person (AP-182, docs/portal.md). -->
<svelte:head>
	<title>{t('watchlist.title')} · AudioARR</title>
</svelte:head>

<PageHeader title={t('watchlist.title')} />

<div
	class="max-w-2xl rounded-lg border border-border bg-surface-raised p-4 uw:max-w-none"
	data-page="narrow"
>
	<Watchlist heading={false} />
</div>
