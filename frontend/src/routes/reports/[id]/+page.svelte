<script lang="ts">
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { can } from '#lib/api/auth.ts';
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
		href={resolve('/reports')}
		class="inline-flex items-center gap-1 text-sm text-fg-muted hover:text-fg"
	>
		<ArrowLeft class="size-4" aria-hidden="true" />
		{t('reports.title')}
	</a>
</p>
<ReportView {id} admin={can(user, 'manage_issues')} login={user?.name ?? null} />
