import { accountSettled, hasSeen, markSeen } from '#lib/account/account.svelte.ts';
import { hintKey } from '#lib/account/hints.ts';
import type { UserInfo } from '#lib/api/auth.ts';
import type { MessageKey } from '#lib/i18n/translate.ts';
import type { InputKind } from '#lib/recap/timing.ts';
import type { Box, Size } from './place.ts';

/*
 * Three tips, each once, where they are first needed (prototype-spec §12, docs/einfuehrung.md):
 * on the first circle of "Seit deinem letzten Besuch", under "Anfragen" on the first book without
 * a state (in the book, `BookView`), and on the tab "Meine Hörbücher" once the first request's
 * cover landed there. The floating ones are drawn by `Tip.svelte` in the app frame. "Seen" is
 * kept at the account, as the introduction's; a tip counts as seen once it shows. None shows
 * before the account said what the person saw, so that a tip does not come again on a browser
 * that never saw it.
 */

type Who = UserInfo | null | undefined;

export type TipName = 'news' | 'ask' | 'mine';

/** When the tip on the circles comes, after Entdecken showed them. */
export const NEWS_AFTER_MS = 900;
/** When the tip on the tab comes, after the cover landed (or the undo toast went, on phones). */
export const MINE_AFTER_MS = 300;

/** Where this browser remembers "seen": per tip and login (the account keeps it too). */
export function tipKey(name: TipName, user: Who): string {
	return hintKey(`tip_${name}`, user?.name ?? '');
}

/** Whether the tip `name` may still show to `user`: the account was asked, and they did not see it. */
export function tipUnseen(name: TipName, user: Who): boolean {
	return !!user && accountSettled(user) && !hasSeen(`tip_${name}`, user);
}

/** The tip shows now: once and only once. Whether it may (it had not shown before). */
export function claimTip(name: TipName, user: Who): boolean {
	if (!tipUnseen(name, user)) return false;
	markSeen(`tip_${name}`, user);
	return true;
}

/**
 * The words of the tip on the circles, for how the person points (`inputKind` of the story): a
 * tap or a click, and how to go on. Under reduced motion the cards do not run by themselves, and
 * the sentence that says so is left out.
 */
export function newsTipText(kind: InputKind, reduced: boolean): MessageKey[] {
	const turn: Record<InputKind, MessageKey> = {
		touch: 'tip.news.turnTouch',
		mouse: 'tip.news.turnMouse',
		arrows: 'tip.news.turnArrows'
	};
	return [
		kind === 'touch' ? 'tip.news.touch' : 'tip.news.click',
		...(reduced ? [] : ['tip.news.runs' as const]),
		turn[kind]
	];
}

/** Room kept to the edges of the screen, and between the tip and what it points at. */
export const TIP_EDGE = 12;
export const TIP_GAP = 14;
/** The arrow is a square of 14 px turned by 45°; its offset is to its own top left corner. */
const ARROW = 14;

export interface TipPlacement {
	/** Where the tip lies: under the part (arrow on top), over it, or to its right. */
	side: 'below' | 'above' | 'right';
	top: number;
	left: number;
	/** Where the arrow sits along the edge that faces the part. */
	arrow: number;
}

/**
 * Where the tip goes next to `target` (prototype `tipOnce`): to its right for a part of the side
 * bar, over it in the lower half of the screen, else under it. It stays on the screen and never
 * covers the side bar (`sidebar`: its width from 900px, else 0); the arrow points at the
 * middle of the part.
 */
export function placeTip(
	target: Box,
	tip: Size,
	screen: Size,
	{ inSidebar, sidebar }: { inSidebar: boolean; sidebar: number }
): TipPlacement {
	const middleX = target.left + target.width / 2;
	const middleY = target.top + target.height / 2;
	if (inSidebar) {
		const top = Math.min(
			Math.max(TIP_EDGE, middleY - 28),
			Math.max(TIP_EDGE, screen.height - tip.height - TIP_EDGE)
		);
		return {
			side: 'right',
			top,
			left: target.left + target.width + TIP_GAP,
			arrow: Math.min(Math.max(TIP_EDGE, middleY - top - ARROW / 2), tip.height - 2 * ARROW)
		};
	}
	const side = middleY > screen.height / 2 ? 'above' : 'below';
	const lowest = sidebar > 0 ? sidebar + TIP_EDGE : TIP_EDGE;
	const left = Math.max(
		lowest,
		Math.min(middleX - tip.width / 2, screen.width - tip.width - TIP_EDGE)
	);
	return {
		side,
		top:
			side === 'above' ? target.top - tip.height - TIP_GAP : target.top + target.height + TIP_GAP,
		left,
		arrow: Math.min(Math.max(TIP_EDGE, middleX - left - ARROW / 2), tip.width - 26)
	};
}

export interface ShownTip {
	name: TipName;
	/** What the tip points at; it gets `aria-describedby` while the tip shows. */
	target: HTMLElement;
	title: MessageKey;
	text: readonly MessageKey[];
}

/** The floating tip that shows, and the landing whose tip waits. */
class Tips {
	current = $state.raw<ShownTip | null>(null);
	/**
	 * The book whose cover landed on "Meine Hörbücher": its tip comes a moment later, on phones
	 * once the undo toast went (`Tip.svelte`). "Rückgängig" takes it back (`dropLanding`).
	 */
	landed = $state<string | null>(null);

	/** Show `tip` if it has not shown to `user` before. Whether it shows. */
	show(tip: ShownTip, user: Who): boolean {
		if (this.current !== null || tip.target.getClientRects().length === 0) return false;
		if (!claimTip(tip.name, user)) return false;
		this.current = tip;
		return true;
	}

	hide(): void {
		this.current = null;
	}

	/** The cover of `asin` landed on the tab after "Anfragen". */
	land(asin: string): void {
		this.landed = asin;
	}

	/** The request of `asin` was undone: no tip says that it lies there now. */
	dropLanding(asin: string): void {
		if (this.landed === asin) this.landed = null;
		if (this.current?.name === 'mine') this.hide();
	}
}

export const tips = new Tips();
