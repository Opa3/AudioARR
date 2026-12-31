<script lang="ts">
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { t } from '#lib/i18n/index.svelte.ts';

	// The three views of the statistics, each a page of its own.
	const tabs = [
		{ route: '/stats', label: 'stats.tab.overview' },
		{ route: '/stats/people', label: 'stats.tab.people' },
		{ route: '/stats/tech', label: 'stats.tab.tech' }
	] as const;
</script>

<nav aria-label={t('stats.tab.label')} class="flex gap-1 overflow-x-auto border-b border-border">
	{#each tabs as tab (tab.route)}
		{@const active = page.url.pathname === resolve(tab.route)}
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
