import type { Language } from '#lib/api/catalog.ts';
import { getMe, updateMe, type FallbackChoice, type Me } from '#lib/api/users.ts';
import { setDefaultLanguage } from '#lib/discover/language.ts';
import { pairLanguages, withPair, withPreferred, type LanguagePair } from './languages.ts';

/**
 * The own audiobook languages of the person, as the profile and the first card of the
 * introduction change them: the same setting in both places, kept for the account
 * (`PATCH /users/me`). A choice shows at once; the server's answer has the last word, and only
 * the answer to the last choice is taken. Entdecken behind follows at once (`setDefaultLanguage`).
 */
export class OwnLanguages {
	/** `Me` as last known; `null` until it is loaded. */
	me = $state.raw<Me | null>(null);
	/** Loading `Me` failed: nothing can be chosen. */
	loadProblem = $state(false);
	/** What became of the last choice. */
	saving = $state<'idle' | 'saved' | 'problem'>('idle');
	/** Counts the choices: only the answer to the last one is taken. */
	#turn = 0;

	async load(): Promise<void> {
		try {
			this.me = await getMe();
		} catch {
			this.loadProblem = true;
		}
	}

	/** Both languages of `pair` at once ("Deutsch, sonst Englisch"). */
	choosePair(pair: LanguagePair): Promise<void> {
		if (!this.me) return Promise.resolve();
		const { preferred, fallback } = pairLanguages(pair);
		return this.#change(withPair(this.me, pair), {
			default_language: preferred,
			fallback_language: fallback
		});
	}

	/** The preferred language only: for someone who may not request and has no fallback. */
	chooseLanguage(language: Language): Promise<void> {
		if (!this.me) return Promise.resolve();
		return this.#change(withPreferred(this.me, language), { default_language: language });
	}

	async #change(
		expected: Me,
		changes: { default_language?: Language; fallback_language?: FallbackChoice }
	): Promise<void> {
		const before = this.me;
		const mine = ++this.#turn;
		this.me = expected;
		this.saving = 'idle';
		setDefaultLanguage(expected.default_language);
		try {
			const answer = await updateMe(changes);
			if (mine !== this.#turn) return;
			this.me = answer;
			this.saving = 'saved';
		} catch {
			if (mine !== this.#turn) return;
			this.me = before;
			this.saving = 'problem';
		}
		if (this.me) setDefaultLanguage(this.me.default_language);
	}
}
