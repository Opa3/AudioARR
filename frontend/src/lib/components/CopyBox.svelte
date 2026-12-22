<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';

	/**
	 * A line of text to copy (a line for the compose file, a command): the text in a box and a
	 * button that puts it on the clipboard. The clipboard only works on a secure page (https or
	 * localhost); on a plain http address the button selects the text instead, so Ctrl+C does it.
	 */
	let { text, label }: { text: string; label: string } = $props();

	let done = $state<'copied' | 'selected' | null>(null);
	let box = $state<HTMLElement | null>(null);

	async function copy(): Promise<void> {
		try {
			await navigator.clipboard.writeText(text);
			done = 'copied';
		} catch {
			if (box) {
				const range = document.createRange();
				range.selectNodeContents(box);
				const selection = window.getSelection();
				selection?.removeAllRanges();
				selection?.addRange(range);
			}
			done = 'selected';
		}
		setTimeout(() => (done = null), 3000);
	}
</script>

<div class="flex min-w-0 flex-wrap items-stretch gap-2">
	<code
		bind:this={box}
		aria-label={label}
		class="min-w-0 flex-1 rounded-md border border-border bg-surface-sunken px-3 py-1.5 font-mono text-xs leading-relaxed [overflow-wrap:anywhere]"
		>{text}</code
	>
	<button
		type="button"
		onclick={copy}
		class="rounded-md border border-border px-3 py-1.5 text-sm font-medium hover:bg-surface-sunken"
		aria-live="polite"
	>
		{done === 'copied'
			? t('updates.copied')
			: done === 'selected'
				? t('updates.copySelected')
				: t('updates.copy')}
	</button>
</div>
