<script lang="ts">
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { t } from '#lib/i18n/index.svelte.ts';
	import NotificationSettings from '#lib/notifications/NotificationSettings.svelte';
</script>

<svelte:head>
	<title>{t('personal.title')} · AudioARR</title>
</svelte:head>

<PageHeader title={t('personal.title')} />
<div data-page="narrow">
	<NotificationSettings />
</div>
