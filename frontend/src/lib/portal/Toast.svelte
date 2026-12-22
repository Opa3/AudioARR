<script lang="ts">
	import { viewHeading } from '#lib/book/open.svelte.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { transitionOf } from '#lib/motion.ts';
	import type { Attachment } from 'svelte/attachments';
	import type { TransitionConfig } from 'svelte/transition';
	import { toast } from './toast.svelte.ts';

	/*
	 * The toast of the request app and its one polite live region (docs/oberflaeche.md
	 * #request-app-nutzer). Mounted once in the app frame, after the part that turns inert while
	 * a book lies over the view, so that "Rückgängig" stays in reach of pointer and keyboard. Paper
	 * on ink, no shadow: above the bar at the bottom on phones, centred in the content beside the
	 * side bar from 900px. Clicks on it pass the click shield (`data-toast`).
	 */

	let box = $state<HTMLElement | null>(null);

	/** Up from below its place with a fade, and down again when it goes (`MOTION.toastIn`, `toastOut`). */
	function rise(_node: Element, motion: 'toastIn' | 'toastOut'): TransitionConfig {
		return {
			...transitionOf(motion),
			css: (progress) => `transform: translateY(${(1 - progress) * 140}%); opacity: ${progress};`
		};
	}

	/** The pointer resting on the toast or the focus inside it keeps it there. */
	const holds: Attachment<HTMLElement> = (node) => {
		const enter = () => toast.hold('hover', true);
		const leave = () => toast.hold('hover', false);
		const focusIn = () => toast.hold('focus', true);
		const focusOut = (event: FocusEvent) => {
			if (!node.contains(event.relatedTarget as Node | null)) toast.hold('focus', false);
		};
		node.addEventListener('mouseenter', enter);
		node.addEventListener('mouseleave', leave);
		node.addEventListener('focusin', focusIn);
		node.addEventListener('focusout', focusOut);
		return () => {
			node.removeEventListener('mouseenter', enter);
			node.removeEventListener('mouseleave', leave);
			node.removeEventListener('focusin', focusIn);
			node.removeEventListener('focusout', focusOut);
		};
	};

	/** Undo, and give the focus a place that is still there when it was on the toast. */
	function undo(): void {
		const focused = box?.contains(document.activeElement) ?? false;
		const undone = toast.undo();
		if (!undone || !focused) return;
		const target = undone.focusAfterUndo?.() ?? viewHeading();
		target?.focus({ preventScroll: true });
	}
</script>

<div role="status" class="sr-only">{toast.spoken}</div>

{#if toast.current}
	{@const shown = toast.current}
	<div
		bind:this={box}
		{@attach holds}
		data-toast
		in:rise={'toastIn'}
		out:rise={'toastOut'}
		class="fixed right-3 bottom-[calc(4.75rem+env(safe-area-inset-bottom))] left-3 z-40 mx-auto flex max-w-[27.5rem] items-center gap-3 rounded-[0.875rem] bg-accent py-3 pr-3 pl-4 text-sm text-accent-fg desktop:right-auto desktop:bottom-6 desktop:left-[calc(50%+7.25rem-13.75rem)] desktop:mx-0 desktop:w-[27.5rem]"
	>
		<p class="min-w-0 flex-1">
			<b class="block text-[0.9375rem]">{shown.title}</b>
			{shown.text}
		</p>
		{#if shown.undo}
			<button
				type="button"
				onclick={undo}
				class="h-button-sm shrink-0 rounded-button bg-accent-fg/8 px-3.5 font-bold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent-fg"
			>
				{t('portal.toast.undo')}
			</button>
		{/if}
	</div>
{/if}
