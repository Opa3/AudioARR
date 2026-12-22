import { t, type MessageKey } from '#lib/i18n/index.svelte.ts';
import type { Params } from '#lib/i18n/translate.ts';

/*
 * The one toast of the request app (portal prototype, docs/oberflaeche.md#request-app-nutzer):
 * a short note at the bottom after asking for a book or withdrawing a request, with
 * "Rückgängig" for 6 seconds. One at a time: a new one replaces the old one. It waits while
 * the pointer rests on it or the focus is inside it, and starts its 6 seconds afresh after.
 *
 * The same module keeps the one polite live region of the request app (`announce`): screen
 * readers hear the toast and every other short news without the focus moving.
 */

type Translate = (key: MessageKey, params?: Params) => string;

/** How long a toast stays, and so how long "Rückgängig" is offered. */
export const TOAST_MS = 6000;

export interface ToastInput {
	/** The bold first line: "Angefragt", "Anfrage zurückgezogen", or a sentence of the server. */
	title: string;
	/** The second line: the title of the book or the series. */
	text: string;
	/** Offered as "Rückgängig" while the toast shows. It deals with its own failures. */
	undo?: () => unknown;
	/**
	 * Where the keyboard focus goes after "Rückgängig", when it was in the toast: for example
	 * the light button of the open book. Without it, or when it gives nothing, the view's h1.
	 */
	focusAfterUndo?: () => HTMLElement | null | undefined;
}

export interface ShownToast extends ToastInput {
	/** Tells one toast from the next, also with the same words. */
	readonly id: number;
}

/** What keeps a toast from going: the pointer resting on it, or the focus inside it. */
export type ToastHold = 'hover' | 'focus';

/** A text as a sentence: with a full stop unless it ends with one already. */
function sentence(words: string): string {
	const trimmed = words.trim();
	return /[.!?…]$/u.test(trimmed) ? trimmed : `${trimmed}.`;
}

/**
 * What screen readers hear: "Angefragt. Der Marsianer.", and with "Rückgängig" also "Du kannst
 * es 6 Sekunden lang rückgängig machen."
 */
export function toastSpeech(input: ToastInput, translate: Translate): string {
	const parts = [input.title, input.text].filter((part) => part.trim() !== '').map(sentence);
	if (input.undo) parts.push(translate('portal.toast.undoHint'));
	return parts.join(' ');
}

/** On the next frame, so that a live region hears a change; a moment later without frames. */
function nextFrame(run: () => void): void {
	if (typeof requestAnimationFrame === 'function') requestAnimationFrame(() => run());
	else setTimeout(run, 0);
}

class Toaster {
	/** The toast on screen, or null. */
	current = $state.raw<ShownToast | null>(null);
	/** The words of the live region. */
	spoken = $state('');

	#timer: ReturnType<typeof setTimeout> | null = null;
	#holds = new Set<ToastHold>();
	#shown = 0;
	#said = 0;

	/** Show a toast in place of any other, say it, and let it go after 6 seconds. */
	show(input: ToastInput): void {
		this.current = { ...input, id: ++this.#shown };
		this.announce(toastSpeech(input, t));
		this.#arm();
	}

	/** Take the toast away. What held it goes with it: the box it rested on is gone. */
	hide(): void {
		this.#stop();
		this.#holds.clear();
		this.current = null;
	}

	/** The pointer or the focus came (`on`) or left: the time stops, or starts afresh. */
	hold(reason: ToastHold, on: boolean): void {
		if (on) {
			this.#holds.add(reason);
			this.#stop();
			return;
		}
		this.#holds.delete(reason);
		this.#arm();
	}

	/** "Rückgängig": take the toast away and undo. The toast it was, or null without undo. */
	undo(): ShownToast | null {
		const shown = this.current;
		if (!shown?.undo) return null;
		this.hide();
		void shown.undo();
		return shown;
	}

	/** Say `text` in the live region: emptied first, so the same words are heard again. */
	announce(text: string): void {
		const turn = ++this.#said;
		this.spoken = '';
		nextFrame(() => {
			if (turn === this.#said) this.spoken = text;
		});
	}

	#arm(): void {
		this.#stop();
		const shown = this.current;
		if (shown === null || this.#holds.size > 0) return;
		this.#timer = setTimeout(() => {
			if (this.current?.id === shown.id) this.hide();
		}, TOAST_MS);
	}

	#stop(): void {
		if (this.#timer === null) return;
		clearTimeout(this.#timer);
		this.#timer = null;
	}
}

/** The toast of the request app; `Toast.svelte` in the app frame shows it. */
export const toast = new Toaster();

/** Say something short to screen readers, politely ("Gemerkt", "Nicht mehr gemerkt"). */
export function announce(text: string): void {
	toast.announce(text);
}
