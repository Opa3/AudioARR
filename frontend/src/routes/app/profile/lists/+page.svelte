<script lang="ts">
	import { page } from '$app/state';
	import { can } from '#lib/api/auth.ts';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { t } from '#lib/i18n/index.svelte.ts';
	import ListsOverview from '#lib/lists/ListsOverview.svelte';
	import { permissionLabel } from '#lib/roles.ts';

	const user = $derived(page.data.auth?.user ?? null);
</script>

<svelte:head>
	<title>{t('lists.ownTitle')} · AudioARR</title>
</svelte:head>

<PageHeader title={t('lists.ownTitle')} />
{#if can(user, 'request_advanced')}
	<p class="mb-4 max-w-3xl text-fg-muted">{t('lists.ownHelp')}</p>
	<ListsOverview area="app" />
{:else}
	<p class="max-w-3xl text-fg-muted">
		{t('lists.notAllowed', { permission: permissionLabel('request_advanced') })}
	</p>
{/if}
