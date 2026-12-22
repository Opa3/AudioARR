import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { i18n } from '#lib/i18n/index.svelte.ts';
import { translate, type MessageKey, type Params } from '#lib/i18n/translate.ts';
import { announce, toast, toastSpeech, TOAST_MS } from './toast.svelte.ts';

const de = (key: MessageKey, params?: Params) => translate('de', key, params);
const en = (key: MessageKey, params?: Params) => translate('en', key, params);

describe('toast', () => {
	beforeEach(() => {
		vi.useFakeTimers();
		i18n.locale = 'de';
		toast.hide();
	});

	afterEach(() => {
		toast.hide();
		vi.useRealTimers();
	});

	it('shows one toast for 6 seconds', () => {
		toast.show({ title: 'Angefragt', text: 'Der Marsianer' });
		expect(toast.current).toMatchObject({ title: 'Angefragt', text: 'Der Marsianer' });

		vi.advanceTimersByTime(TOAST_MS - 1);
		expect(toast.current).not.toBeNull();
		vi.advanceTimersByTime(1);
		expect(toast.current).toBeNull();
	});

	it('replaces the toast before, with 6 seconds of its own', () => {
		toast.show({ title: 'Angefragt', text: 'Der Marsianer' });
		const first = toast.current?.id;
		vi.advanceTimersByTime(4000);

		toast.show({ title: 'Anfrage zurückgezogen', text: 'Der Marsianer' });
		expect(toast.current?.title).toBe('Anfrage zurückgezogen');
		expect(toast.current?.id).not.toBe(first);

		vi.advanceTimersByTime(4000);
		expect(toast.current).not.toBeNull();
		vi.advanceTimersByTime(2000);
		expect(toast.current).toBeNull();
	});

	it('waits while the pointer rests on it and starts afresh after', () => {
		toast.show({ title: 'Angefragt', text: 'Der Marsianer' });
		vi.advanceTimersByTime(5000);
		toast.hold('hover', true);
		vi.advanceTimersByTime(60_000);
		expect(toast.current).not.toBeNull();

		toast.hold('hover', false);
		vi.advanceTimersByTime(TOAST_MS - 1);
		expect(toast.current).not.toBeNull();
		vi.advanceTimersByTime(1);
		expect(toast.current).toBeNull();
	});

	it('waits as long as the pointer or the focus holds it', () => {
		toast.show({ title: 'Angefragt', text: 'Der Marsianer' });
		toast.hold('focus', true);
		toast.hold('hover', true);
		toast.hold('hover', false);
		vi.advanceTimersByTime(TOAST_MS * 2);
		expect(toast.current).not.toBeNull();

		toast.hold('focus', false);
		vi.advanceTimersByTime(TOAST_MS);
		expect(toast.current).toBeNull();
	});

	it('lets a new toast go again after the one held was taken away', () => {
		toast.show({ title: 'Angefragt', text: 'Der Marsianer', undo: () => undefined });
		toast.hold('hover', true);
		toast.undo();

		toast.show({ title: 'Angefragt', text: 'Der Hobbit' });
		vi.advanceTimersByTime(TOAST_MS);
		expect(toast.current).toBeNull();
	});

	it('undoes once and goes', () => {
		const undo = vi.fn();
		toast.show({ title: 'Angefragt', text: 'Der Marsianer', undo });

		const undone = toast.undo();
		expect(undone?.text).toBe('Der Marsianer');
		expect(undo).toHaveBeenCalledOnce();
		expect(toast.current).toBeNull();

		expect(toast.undo()).toBeNull();
		expect(undo).toHaveBeenCalledOnce();
	});

	it('has nothing to undo without undo', () => {
		toast.show({ title: 'Das lässt sich nicht mehr rückgängig machen', text: 'Der Marsianer' });
		expect(toast.undo()).toBeNull();
		expect(toast.current).not.toBeNull();
	});

	it('is gone with its undo once its time is up', () => {
		const undo = vi.fn();
		toast.show({ title: 'Angefragt', text: 'Der Marsianer', undo });
		vi.advanceTimersByTime(TOAST_MS);
		expect(toast.undo()).toBeNull();
		expect(undo).not.toHaveBeenCalled();
	});

	it('says the toast in the live region a frame later', () => {
		toast.show({ title: 'Angefragt', text: 'Der Marsianer', undo: () => undefined });
		expect(toast.spoken).toBe('');
		vi.advanceTimersByTime(20);
		expect(toast.spoken).toBe(
			'Angefragt. Der Marsianer. Du kannst es 6 Sekunden lang rückgängig machen.'
		);
	});

	it('says the same words again', () => {
		announce('Gemerkt');
		vi.advanceTimersByTime(20);
		expect(toast.spoken).toBe('Gemerkt');

		announce('Gemerkt');
		expect(toast.spoken).toBe('');
		vi.advanceTimersByTime(20);
		expect(toast.spoken).toBe('Gemerkt');
	});

	it('says only the last of two quick news', () => {
		announce('Gemerkt');
		announce('Nicht mehr gemerkt');
		vi.advanceTimersByTime(20);
		expect(toast.spoken).toBe('Nicht mehr gemerkt');
	});
});

describe('toastSpeech', () => {
	it('makes sentences of both lines', () => {
		expect(toastSpeech({ title: 'Anfrage zurückgezogen', text: 'Der Hobbit' }, de)).toBe(
			'Anfrage zurückgezogen. Der Hobbit.'
		);
	});

	it('keeps the full stop a text has', () => {
		expect(toastSpeech({ title: 'Angefragt', text: 'Wer bist du?' }, de)).toBe(
			'Angefragt. Wer bist du?'
		);
	});

	it('tells how long it can be undone', () => {
		expect(
			toastSpeech({ title: 'Requested', text: 'The Martian', undo: () => undefined }, en)
		).toBe('Requested. The Martian. You have 6 seconds to undo it.');
	});
});
