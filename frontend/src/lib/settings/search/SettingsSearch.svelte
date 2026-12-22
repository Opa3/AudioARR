<script lang="ts">
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { getOtherSettings, type OtherSettings } from '#lib/api/settingsSearch.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import type { Locale, MessageKey } from '#lib/i18n/translate.ts';
	import { ExternalLink, Search } from '@lucide/svelte';
	import type { SettingsTabRoute } from '../tabs.ts';
	import { buildIndex } from './build.ts';
	import { pieces, searchEntries, typedWords } from './match.ts';
	import { idOf, reveal } from './reveal.ts';
	import type { OtherEntry, SearchEntry } from './types.ts';

	/**
	 * The search field at the top of the settings: finds a setting of this app by what it is
	 * called or what its help says, and takes the person there. With the switch on (Einstellungen
	 * → Verbindungen) it also lists what the settings of the other app hold, with a link to it.
	 */

	/** Hits shown of this app and of the other one; the rest is counted. */
	const OWN_SHOWN = 12;
	const OTHER_SHOWN = 8;

	const inputId = $props.id();

	let query = $state('');
	let box = $state<HTMLElement | null>(null);
	let input = $state<HTMLInputElement | null>(null);

	const typed = $derived(query.trim());
	const index = $derived(buildIndex(i18n.locale));
	const ownHits = $derived(searchEntries(index, typed));

	// The other app's settings are asked once the person starts to type, once per language.
	let other = $state<OtherSettings | null>(null);
	let otherFor: Locale | null = null;

	$effect(() => {
		const locale = i18n.locale;
		if (typed === '' || otherFor === locale) return;
		otherFor = locale;
		void getOtherSettings(locale).then(
			(answer) => {
				if (otherFor === locale) other = answer;
			},
			() => {
				// The search works without it; the next language or visit asks again.
				if (otherFor === locale) otherFor = null;
			}
		);
	});

	const otherHits = $derived(
		other?.state === 'ok' && other.entries.length > 0 ? searchEntries(other.entries, typed) : []
	);
	const otherProblem = $derived(
		other && other.enabled && other.state !== 'ok'
			? (`settingsSearch.other.${other.state}` as MessageKey)
			: null
	);

	const ownShown = $derived(ownHits.slice(0, OWN_SHOWN));
	const otherShown = $derived(otherHits.slice(0, OTHER_SHOWN));
	const hidden = $derived(
		ownHits.length - ownShown.length + (otherHits.length - otherShown.length)
	);
	const found = $derived(ownHits.length + otherHits.length);

	function crumb(entry: SearchEntry): string {
		if (entry.kind === 'tab') return t('settingsSearch.kind.tab');
		return entry.group ? `${entry.tab} › ${entry.group}` : entry.tab;
	}

	/** Where a hit of this app leads: its page, with the anchor of the setting. */
	function href(entry: SearchEntry): string {
		const [path, anchor] = entry.path.split('#');
		return resolve(path as SettingsTabRoute) + (anchor ? `#${anchor}` : '');
	}

	async function open(event: MouseEvent, entry: SearchEntry): Promise<void> {
		// A click with a key held (a new tab) is left to the browser.
		if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) {
			return;
		}
		event.preventDefault();
		const [path, anchor] = entry.path.split('#');
		const target = href(entry);
		// Going where the person already is changes no address, so nothing else would show it.
		const there = page.url.pathname === path && page.url.hash === (anchor ? `#${anchor}` : '');
		query = '';
		// eslint-disable-next-line svelte/no-navigation-without-resolve -- resolved in `href`
		await goto(target, { reset: false });
		const id = anchor ? idOf(`#${anchor}`) : null;
		if (there && id) reveal(id);
	}

	function links(): HTMLAnchorElement[] {
		return [...(box?.querySelectorAll<HTMLAnchorElement>('a[data-hit]') ?? [])];
	}

	function fieldKeys(event: KeyboardEvent): void {
		if (event.key === 'ArrowDown') {
			const first = links()[0];
			if (!first) return;
			event.preventDefault();
			first.focus();
		} else if (event.key === 'Enter') {
			const first = links()[0];
			if (!first) return;
			event.preventDefault();
			first.click();
		} else if (event.key === 'Escape' && query !== '') {
			event.preventDefault();
			query = '';
		}
	}

	function hitKeys(event: KeyboardEvent): void {
		const all = links();
		const at = all.indexOf(event.currentTarget as HTMLAnchorElement);
		if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
			event.preventDefault();
			const next = at + (event.key === 'ArrowDown' ? 1 : -1);
			if (next < 0) input?.focus();
			else all[Math.min(next, all.length - 1)]?.focus();
		} else if (event.key === 'Escape') {
			event.preventDefault();
			query = '';
			input?.focus();
		}
	}
</script>

{#snippet marked(text: string)}
	{#each pieces(text, typed) as piece, at (at)}
		{#if piece.marked}<mark class="rounded-sm bg-accent-soft text-fg">{piece.text}</mark
			>{:else}{piece.text}{/if}
	{/each}
{/snippet}

{#snippet hit(entry: SearchEntry, address: string, external: boolean)}
	<li>
		<!-- eslint-disable svelte/no-navigation-without-resolve -- resolved in `href`, or the address of the other app -->
		<a
			href={address}
			data-hit
			target={external ? '_blank' : undefined}
			rel={external ? 'noopener noreferrer' : undefined}
			onclick={external ? undefined : (event) => void open(event, entry)}
			onkeydown={hitKeys}
			class="grid gap-0.5 px-4 py-2.5 outline-none hover:bg-surface-hover focus-visible:bg-surface-hover"
		>
			<span class="flex items-center gap-1.5 text-xs text-fg-muted">
				<span class="min-w-0 truncate">{crumb(entry)}</span>
				{#if external}
					<ExternalLink class="size-3 shrink-0" aria-hidden="true" />
				{/if}
			</span>
			<span class="text-sm font-medium">{@render marked(entry.label)}</span>
			{#if entry.text}
				<span class="line-clamp-2 text-sm text-fg-muted">{@render marked(entry.text)}</span>
			{/if}
		</a>
		<!-- eslint-enable svelte/no-navigation-without-resolve -->
	</li>
{/snippet}

<div bind:this={box} class="mb-5" role="search">
	<label for={inputId} class="sr-only">{t('settingsSearch.label')}</label>
	<div class="relative">
		<Search
			class="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-fg-faint"
			aria-hidden="true"
		/>
		<input
			id={inputId}
			bind:this={input}
			bind:value={query}
			onkeydown={fieldKeys}
			type="search"
			autocomplete="off"
			spellcheck="false"
			enterkeyhint="go"
			placeholder={t('settingsSearch.placeholder')}
			class="w-full rounded-md border border-border bg-surface py-2 pr-3 pl-9 text-sm placeholder:text-fg-faint"
		/>
	</div>

	<p class="sr-only" aria-live="polite">
		{typed ? t('settingsSearch.count', { count: found }) : ''}
	</p>

	{#if typed !== '' && typedWords(typed).length > 0}
		<div
			class="mt-2 max-h-[min(34rem,70vh)] overflow-y-auto rounded-lg border border-border bg-surface-raised"
			aria-label={t('settingsSearch.results')}
			role="region"
		>
			{#if ownHits.length > 0}
				<ul class="divide-y divide-border">
					{#each ownShown as { entry } (entry.id)}
						{@render hit(entry, href(entry), false)}
					{/each}
				</ul>
			{/if}

			{#if other?.state === 'ok' && otherHits.length > 0}
				<h3
					class="flex items-center gap-1.5 border-y border-border bg-surface-sunken px-4 py-1.5 text-xs font-semibold text-fg-muted"
				>
					{t('settingsSearch.other.title', { name: other.name })}
					<span class="sr-only">{t('settingsSearch.other.open', { name: other.name })}</span>
				</h3>
				<ul class="divide-y divide-border">
					{#each otherShown as { entry } (entry.id)}
						{@render hit(entry, (entry as OtherEntry).href, true)}
					{/each}
				</ul>
			{/if}

			{#if found === 0}
				<p class="px-4 py-3 text-sm text-fg-muted">
					{t('settingsSearch.none', { query: typed })}
					{#if other?.state === 'ok'}
						{t('settingsSearch.noneOther', { name: other.name })}
					{/if}
				</p>
			{/if}

			{#if hidden > 0}
				<p class="border-t border-border px-4 py-2 text-xs text-fg-muted">
					{t('settingsSearch.more', { count: hidden })}
				</p>
			{/if}

			{#if otherProblem && other}
				<p class="border-t border-border px-4 py-2 text-xs text-fg-muted">
					{t(otherProblem, { name: other.name })}
				</p>
			{/if}
		</div>
	{/if}
</div>
