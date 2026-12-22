<script lang="ts">
	import { afterNavigate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { accountSettled } from '#lib/account/account.svelte.ts';
	import { can, type UserInfo } from '#lib/api/auth.ts';
	import { desktop } from '#lib/book/open.svelte.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { announce, toast } from '#lib/portal/toast.svelte.ts';
	import { recap } from '#lib/recap/recap.svelte.ts';
	import { inputKind } from '#lib/recap/timing.ts';
	import { prefersReducedMotion } from 'svelte/motion';
	import { MediaQuery } from 'svelte/reactivity';
	import { introShownFirst } from './intro.svelte.ts';
	import { samePage } from './steps.ts';
	import {
		MINE_AFTER_MS,
		NEWS_AFTER_MS,
		newsTipText,
		placeTip,
		tips,
		type TipPlacement
	} from './tips.svelte.ts';

	/**
	 * The floating tips of the request app (prototype-spec §12): a bubble in paper colours next to
	 * what it is about, with "Verstanden". It shows without any motion and never over a book, the
	 * story or the introduction (`layered`). It goes with "Verstanden", a click anywhere else, Esc,
	 * any scroll, a change of the window's size, typing, another page or a layer that opens. The
	 * part it points at is described by its words meanwhile, and screen readers hear them once.
	 *
	 * Two of the three come from here: on the first circle of "Seit deinem letzten Besuch" when
	 * Entdecken shows them, and on the tab "Meine Hörbücher" after a cover landed there. The third
	 * stands in the book under "Anfragen" (`BookView`).
	 */
	let { user, layered }: { user: UserInfo | null; layered: boolean } = $props();

	const shown = $derived(tips.current);
	let box = $state<HTMLDivElement | null>(null);
	let placement = $state.raw<TipPlacement | null>(null);
	const textId = $props.id();

	const fine = new MediaQuery('(hover: hover) and (pointer: fine)');

	/** The parts on screen: the first visible of those that match. */
	function visible(selector: string): HTMLElement | null {
		for (const element of document.querySelectorAll<HTMLElement>(selector)) {
			if (element.getClientRects().length > 0) return element;
		}
		return null;
	}

	// The tip on the circles: once per page load, when Entdecken first shows them, unless the
	// introduction came first (prototype: not after the introduction or the story).
	let newsTried = false;
	const onStart = $derived(samePage(page.url.pathname, resolve('/app')));
	$effect(() => {
		if (newsTried || !onStart || layered || recap.items.length === 0) return;
		// Not before the account said what the person saw: this runs again once it did.
		if (!accountSettled(user)) return;
		const timer = setTimeout(() => {
			newsTried = true;
			if (introShownFirst()) return;
			const circle = visible('main [data-recap-key]');
			if (!circle) return;
			tips.show(
				{
					name: 'news',
					target: circle,
					title: 'tip.news.title',
					text: newsTipText(
						inputKind({ fine: fine.current, wide: desktop.current }),
						prefersReducedMotion.current
					)
				},
				user
			);
		}, NEWS_AFTER_MS);
		return () => clearTimeout(timer);
	});

	// The tip on "Meine Hörbücher" after the first cover landed there: on phones once the undo
	// toast went, from 900px at once; a moment later either way. Not over a layer: the next
	// landing tries again.
	$effect(() => {
		if (tips.landed === null) return;
		if (!desktop.current && toast.current !== null) return;
		const timer = setTimeout(() => {
			tips.landed = null;
			if (layered || !can(user, 'request')) return;
			const tab = visible('[data-tour~="nav-mine"]');
			if (!tab) return;
			tips.show(
				{ name: 'mine', target: tab, title: 'tip.mine.title', text: ['tip.mine.text'] },
				user
			);
		}, MINE_AFTER_MS);
		return () => clearTimeout(timer);
	});

	// A layer over the page takes the tip away.
	$effect(() => {
		if (layered) tips.hide();
	});

	afterNavigate(() => tips.hide());

	// While it shows: the part is described by it, and screen readers hear it once.
	$effect(() => {
		const tip = shown;
		if (!tip) return;
		const before = tip.target.getAttribute('aria-describedby');
		tip.target.setAttribute('aria-describedby', textId);
		announce(`${t(tip.title)}. ${tip.text.map((key) => t(key)).join(' ')}`);
		return () => {
			if (before === null) tip.target.removeAttribute('aria-describedby');
			else tip.target.setAttribute('aria-describedby', before);
		};
	});

	// Placed once its size is known; it does not follow the page, any scroll takes it away.
	$effect(() => {
		const tip = shown;
		placement = null;
		if (!tip || !box) return;
		const rect = tip.target.getBoundingClientRect();
		const sidebar = document.querySelector('aside');
		const sidebarWidth = sidebar && sidebar.getClientRects().length > 0 ? sidebar.offsetWidth : 0;
		placement = placeTip(
			{ top: rect.top, left: rect.left, width: rect.width, height: rect.height },
			{ width: box.offsetWidth, height: box.offsetHeight },
			{ width: window.innerWidth, height: window.innerHeight },
			{ inSidebar: tip.target.closest('aside') !== null, sidebar: sidebarWidth }
		);
	});

	function away(event: Event): void {
		if (!shown) return;
		const target = event.target instanceof Node ? event.target : null;
		if (event.type === 'click' && target && box?.contains(target)) return;
		tips.hide();
	}

	function keydown(event: KeyboardEvent): void {
		if (!shown || event.key !== 'Escape') return;
		event.preventDefault();
		event.stopPropagation();
		tips.hide();
	}
</script>

<svelte:document
	onclickcapture={away}
	onscrollcapture={away}
	oninputcapture={away}
	onkeydowncapture={keydown}
/>
<svelte:window onresize={away} />

{#if shown}
	<div
		bind:this={box}
		data-tip={shown.name}
		data-side={placement?.side}
		class="tip fixed z-25 w-65 rounded-[0.875rem] bg-accent py-3.5 pr-3.5 pb-3 pl-4 text-sm text-accent-fg desktop:w-70"
		style:top="{placement?.top ?? 0}px"
		style:left="{placement?.left ?? 0}px"
		style:--arrow="{placement?.arrow ?? 0}px"
		style:visibility={placement ? 'visible' : 'hidden'}
	>
		<b class="mb-0.5 block text-[0.9375rem]">{t(shown.title)}</b>
		<span id={textId}>{shown.text.map((key) => t(key)).join(' ')}</span>
		<br />
		<button
			type="button"
			onclick={() => tips.hide()}
			class="mt-2.5 h-button-sm rounded-button bg-accent-fg px-3.5 text-sm font-bold text-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent-fg"
		>
			{t('tip.understood')}
		</button>
	</div>
{/if}

<style>
	/* The arrow: a square of the tip's colour turned by 45°, on the edge that faces the part. */
	.tip::after {
		content: '';
		position: absolute;
		width: 14px;
		height: 14px;
		background: inherit;
		transform: rotate(45deg);
	}

	.tip[data-side='below']::after {
		top: -6px;
		left: var(--arrow);
	}

	.tip[data-side='above']::after {
		bottom: -6px;
		left: var(--arrow);
	}

	.tip[data-side='right']::after {
		top: var(--arrow);
		left: -6px;
	}
</style>
