<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import { Search } from '@lucide/svelte';

	/** The search field of the request app: books, series, authors and narrators. */
	let { value = '', onsearch }: { value?: string; onsearch: (query: string) => void } = $props();

	// Follows the address (back and forward), and the user types over it.
	let query = $derived(value);

	function submit(event: SubmitEvent): void {
		event.preventDefault();
		const trimmed = query.trim();
		if (trimmed) onsearch(trimmed);
	}
</script>

<form role="search" onsubmit={submit} class="flex w-full max-w-2xl gap-2">
	<label class="relative flex-1">
		<span class="sr-only">{t('discover.searchLabel')}</span>
		<Search
			class="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-fg-muted"
			aria-hidden="true"
		/>
		<input
			type="search"
			bind:value={query}
			placeholder={t('discover.searchPlaceholder')}
			enterkeyhint="search"
			class="w-full rounded-md border border-border bg-surface-raised py-2 pr-3 pl-9 text-sm"
		/>
	</label>
	<button
		type="submit"
		class="rounded-md bg-accent px-4 py-2 text-sm font-medium text-accent-fg disabled:opacity-50"
		disabled={query.trim() === ''}
	>
		{t('discover.searchSubmit')}
	</button>
</form>
