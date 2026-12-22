<script lang="ts">
	import PageHeader from '#lib/components/PageHeader.svelte';
	import UserList from '#lib/settings/UserList.svelte';
	import { t } from '#lib/i18n/index.svelte.ts';
</script>

<PageHeader title={t('users.title')} />

<div class="max-w-3xl uw:max-w-none">
	<UserList />
</div>
