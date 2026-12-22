<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import { Search, X } from '@lucide/svelte';

	/**
	 * The search field of Entdecken (prototype-spec §4.1): the whole field is one label with the
	 * magnifier, the text and, once something is typed, the X that clears it. The results show
	 * as one types; Enter only closes the keyboard.
	 */
	let {
		value = $bindable(''),
		oninput
	}: {
		value?: string;
		/** The person typed or cleared the field. */
		oninput: () => void;
	} = $props();

	let input = $state<HTMLInputElement | null>(null);

	function clear(): void {
		value = '';
		oninput();
		input?.focus();
	}

	function submit(event: SubmitEvent): void {
		event.preventDefault();
		input?.blur();
	}
</script>

<form role="search" onsubmit={submit}>
	<label
		class="flex h-13 items-center gap-2.5 rounded-[0.875rem] border border-border bg-surface-raised px-4 text-base text-fg-muted focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-fg desktop:h-14 desktop:max-w-[38.75rem]"
	>
		<Search class="size-5 shrink-0" aria-hidden="true" />
		<input
			bind:this={input}
			bind:value
			{oninput}
			type="search"
			placeholder={t('portal.search.placeholder')}
			aria-label={t('portal.search.label')}
			autocomplete="off"
			enterkeyhint="search"
			class="min-w-0 flex-1 appearance-none bg-transparent text-fg outline-none placeholder:text-fg-faint [&::-webkit-search-cancel-button]:hidden [&::-webkit-search-cancel-button]:appearance-none"
		/>
		{#if value !== ''}
			<button
				type="button"
				onclick={clear}
				aria-label={t('portal.search.clear')}
				class="-mr-3 grid size-11 shrink-0 place-items-center rounded-full text-fg-muted hover:text-fg"
			>
				<X class="size-4.5" strokeWidth={2.4} aria-hidden="true" />
			</button>
		{/if}
	</label>
</form>
