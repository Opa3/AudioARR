<script lang="ts">
	import { settingsTabs } from '#lib/admin/pages.ts';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { t } from '#lib/i18n/index.svelte.ts';
	import SettingsSearch from '#lib/settings/search/SettingsSearch.svelte';
	import { idOf, reveal } from '#lib/settings/search/reveal.ts';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import type { LayoutProps } from './$types';

	let { children }: LayoutProps = $props();

	// A hit of the search (also one from the other app) arrives with the anchor of the setting in
	// the address: scroll there, mark it and enter it as soon as the form has loaded.
	$effect(() => {
		void page.url.pathname;
		const id = idOf(page.url.hash);
		if (id) return reveal(id);
	});
</script>

<PageHeader title={t('settings.title')} />

<div class="max-w-3xl">
	<SettingsSearch />
</div>

<nav
	aria-label={t('settings.tab.label')}
	data-tour="settings-tabs"
	class="mb-6 flex gap-1 overflow-x-auto border-b border-border"
>
	{#each settingsTabs as tab (tab.route)}
		{@const active = page.url.pathname === tab.route}
		<a
			href={resolve(tab.route)}
			aria-current={active ? 'page' : undefined}
			class={[
				'-mb-px border-b-2 px-3 py-2 text-sm font-medium whitespace-nowrap',
				active
					? 'border-accent text-fg'
					: 'border-transparent text-fg-muted hover:border-border hover:text-fg'
			]}
		>
			{t(tab.label)}
		</a>
	{/each}
</nav>

<div class="uw-cards grid max-w-3xl grid-cols-1 gap-6">
	{@render children()}
</div>
