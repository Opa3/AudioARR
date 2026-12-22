<script lang="ts">
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { t } from '#lib/i18n/index.svelte.ts';
	import ReportList from '#lib/reports/ReportList.svelte';
</script>

<svelte:head>
	<title>{t('reports.ownTitle')} · AudioARR</title>
</svelte:head>

<PageHeader title={t('reports.ownTitle')} />
<p class="mb-4 max-w-3xl text-fg-muted">{t('reports.ownIntro')}</p>
<ReportList area="app" />
