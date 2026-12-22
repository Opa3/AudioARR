<script lang="ts">
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { isAdmin } from '#lib/api/auth.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import ReportView from '#lib/reports/ReportView.svelte';
	import { ArrowLeft } from '@lucide/svelte';

	const id = $derived(Number(page.params.id));
	const user = $derived(page.data.auth?.user ?? null);
</script>

<svelte:head>
	<title>{t('report.title')} · AudioARR</title>
</svelte:head>

<p class="mb-2" data-page="narrow">
	<a
		href={resolve('/app/reports')}
		class="inline-flex items-center gap-1 text-sm text-fg-muted hover:text-fg"
	>
		<ArrowLeft class="size-4" aria-hidden="true" />
		{t('reports.ownTitle')}
	</a>
</p>
<ReportView {id} area="app" admin={isAdmin(user)} login={user?.name ?? null} />
