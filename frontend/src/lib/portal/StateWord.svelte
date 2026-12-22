<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import { dotClass, stateWord, type Dot, type Standing } from './state.ts';

	/**
	 * One state of the request app: a dot in a fixed colour and the word beside it, in the colour
	 * of the text around it (docs/oberflaeche.md#request-app-nutzer). The word carries the state,
	 * the dot only repeats it. A `standing` from `portalState`, or a `word` with its `dot` for what
	 * is not a request ("Fertig gehört"). `large` for the head of a page.
	 */
	let {
		standing = null,
		word = '',
		dot = 'faint',
		large = false,
		class: extra = ''
	}: {
		standing?: Standing | null;
		word?: string;
		dot?: Dot;
		large?: boolean;
		class?: string;
	} = $props();
</script>

<span
	class={[
		'inline-flex max-w-full items-center font-semibold',
		large ? 'gap-2 text-[0.9375rem]' : 'gap-1.5 text-[0.8125rem]',
		extra
	]}
>
	<span
		class={[
			'shrink-0 rounded-full',
			large ? 'size-2' : 'size-1.75',
			dotClass[standing?.dot ?? dot]
		]}
		aria-hidden="true"
	></span>
	<span class="min-w-0">{standing ? stateWord(standing, t) : word}</span>
</span>
