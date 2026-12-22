<script lang="ts">
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { adminAreaAllows, isAdmin, type UserInfo } from '#lib/api/auth.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { CornerDownLeft, Search } from '@lucide/svelte';
	import { findTargets, type JumpTarget } from './jump.ts';
	import { libraryTools, navGroups, settingsTabs, visible } from './pages.ts';

	/**
	 * "Suchen oder springen" in the top bar of the admin area: type the name of a page or of a
	 * part of the settings and press Enter. Whatever else is typed can be searched for in the
	 * library or in the catalogue. Opens with Ctrl+K (Cmd+K on a Mac) from anywhere.
	 */
	let { user, appHref }: { user: UserInfo | null; appHref: string } = $props();

	let dialog = $state<HTMLDialogElement | null>(null);
	let query = $state('');
	let chosen = $state(0);
	const listId = $props.id();

	const mac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform);

	const pages = $derived.by<JumpTarget[]>(() => {
		const admin = isAdmin(user);
		const found: JumpTarget[] = [];
		for (const group of visible(navGroups, (route) => adminAreaAllows(user, route))) {
			for (const entry of group.entries) {
				found.push({ id: entry.route, label: t(entry.label), href: resolve(entry.route) });
			}
		}
		if (admin) {
			for (const tool of libraryTools) {
				found.push({
					id: tool.route,
					label: t(tool.label),
					hint: t('nav.library'),
					href: resolve(tool.route)
				});
			}
			for (const tab of settingsTabs) {
				found.push({
					id: tab.route,
					label: t(tab.label),
					hint: t('nav.settings'),
					href: resolve(tab.route)
				});
			}
		}
		found.push({ id: 'app', label: t('nav.requestApp'), href: appHref, reload: true });
		return found;
	});

	// What was typed, as a search: in the own library, or in the catalogue to wish for it.
	const searches = $derived.by<JumpTarget[]>(() => {
		const typed = query.trim();
		if (!typed || !isAdmin(user)) return [];
		const asked = new URLSearchParams({ q: typed });
		return [
			{
				id: 'search-library',
				label: t('jump.searchLibrary', { query: typed }),
				href: resolve(`/library?view=books&${asked}`)
			},
			{
				id: 'search-catalog',
				label: t('jump.searchCatalog', { query: typed }),
				href: resolve(`/wishes?${asked}`)
			}
		];
	});

	const found = $derived([...findTargets(pages, query), ...searches]);
	const current = $derived(found[Math.min(chosen, found.length - 1)] ?? null);

	function show(): void {
		if (!dialog || dialog.open) return;
		query = '';
		chosen = 0;
		dialog.showModal();
	}

	async function go(target: JumpTarget): Promise<void> {
		dialog?.close();
		if (target.reload) {
			window.location.assign(target.href);
			return;
		}
		// eslint-disable-next-line svelte/no-navigation-without-resolve -- resolved where it is built
		await goto(target.href);
	}

	function shortcut(event: KeyboardEvent): void {
		if (event.key.toLowerCase() !== 'k' || !(event.ctrlKey || event.metaKey)) return;
		if (event.altKey || event.shiftKey) return;
		event.preventDefault();
		if (dialog?.open) dialog.close();
		else show();
	}

	function keys(event: KeyboardEvent): void {
		if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
			event.preventDefault();
			if (found.length === 0) return;
			const step = event.key === 'ArrowDown' ? 1 : -1;
			chosen = (Math.min(chosen, found.length - 1) + step + found.length) % found.length;
			document.getElementById(`${listId}-${chosen}`)?.scrollIntoView({ block: 'nearest' });
		} else if (event.key === 'Enter') {
			event.preventDefault();
			if (current) void go(current);
		}
	}
</script>

<svelte:window onkeydown={shortcut} />

<!-- Wide screens: a field in the top bar. Narrow ones: the magnifier. -->
<button
	type="button"
	onclick={show}
	data-tour="jump"
	class="hidden h-9.5 max-w-xl flex-1 items-center gap-2.5 rounded-md border border-border bg-surface-raised pr-2 pl-3 text-left text-sm text-fg-faint hover:border-border-strong lg:flex"
>
	<Search class="size-[1.0625rem] shrink-0" aria-hidden="true" />
	<span class="min-w-0 flex-1 truncate">{t('jump.label')}</span>
	<kbd
		class="grid h-5.5 shrink-0 place-items-center rounded bg-surface-hover px-1.5 font-sans text-xs font-semibold text-fg-muted"
		aria-hidden="true">{mac ? '⌘K' : t('jump.keys')}</kbd
	>
</button>
<button
	type="button"
	onclick={show}
	aria-label={t('jump.label')}
	title={t('jump.label')}
	class="grid size-11 place-items-center rounded-md text-fg-muted hover:text-fg lg:hidden"
>
	<Search class="size-5" aria-hidden="true" />
</button>

<dialog
	bind:this={dialog}
	aria-label={t('jump.label')}
	class="mx-auto mt-[12vh] mb-auto w-[min(36rem,calc(100vw-2rem))] rounded-lg border border-border bg-surface-raised p-0 text-fg shadow-xl backdrop:bg-black/50"
	onclick={(event) => {
		if (event.target === dialog) dialog?.close();
	}}
>
	<div class="grid max-h-[70vh] grid-rows-[auto_1fr]">
		<div class="flex items-center gap-2.5 border-b border-border px-4 text-fg-faint">
			<Search class="size-[1.125rem] shrink-0" aria-hidden="true" />
			<input
				type="text"
				bind:value={query}
				oninput={() => (chosen = 0)}
				onkeydown={keys}
				role="combobox"
				aria-expanded="true"
				aria-controls={listId}
				aria-activedescendant={current ? `${listId}-${found.indexOf(current)}` : undefined}
				aria-label={t('jump.label')}
				placeholder={t('jump.placeholder')}
				autocomplete="off"
				spellcheck="false"
				enterkeyhint="go"
				class="h-12 min-w-0 flex-1 border-0 bg-transparent p-0 text-fg outline-none placeholder:text-fg-faint focus:ring-0"
			/>
		</div>
		<ul id={listId} role="listbox" aria-label={t('jump.label')} class="overflow-y-auto p-1.5">
			{#each found as target, index (target.id)}
				{@const active = target === current}
				<!-- The field above takes the keys; a click picks with the mouse. -->
				<!-- svelte-ignore a11y_click_events_have_key_events -->
				<li
					id={`${listId}-${index}`}
					role="option"
					aria-selected={active}
					onclick={() => void go(target)}
					onpointermove={() => (chosen = index)}
					class={[
						'flex h-10 cursor-pointer items-center gap-3 rounded-md px-2.5 text-sm font-semibold',
						active ? 'bg-surface-hover text-fg' : 'text-fg-muted'
					]}
				>
					<span class="min-w-0 flex-1 truncate">{target.label}</span>
					{#if target.hint}
						<span class="shrink-0 text-[0.8125rem] font-medium text-fg-faint">{target.hint}</span>
					{/if}
					{#if active}
						<CornerDownLeft class="size-4 shrink-0 text-fg-faint" aria-hidden="true" />
					{/if}
				</li>
			{:else}
				<li class="px-2.5 py-3 text-sm text-fg-muted">{t('jump.empty')}</li>
			{/each}
		</ul>
	</div>
</dialog>
