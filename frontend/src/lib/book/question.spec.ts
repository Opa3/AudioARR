import { describe, expect, it } from 'vitest';
import type { Question } from '#lib/api/questions.ts';
import type { Edition, Wish } from '#lib/api/wishes.ts';
import { factPills } from './facts.ts';
import { translate, type MessageKey, type Params } from '#lib/i18n/translate.ts';
import { laterWords } from '#lib/questions/words.ts';
import {
	answerBefore,
	askedWish,
	asBookQuestion,
	asksAbout,
	asksForAnswers,
	bookQuestion,
	newestAnswer,
	offerFacts,
	type FactSource
} from './question.ts';

function question(changes: Partial<Question> = {}): Question {
	return {
		id: 31,
		wish_id: 7,
		request_id: 7,
		reason: 'abridged_only',
		state: 'open',
		asked_by: 'audioarr',
		asked_by_login: null,
		text: null,
		params: {},
		title: 'Der Schwarm',
		book: null,
		offer: null,
		offer_edition: null,
		answer: null,
		answer_text: null,
		asked_at: '2026-11-24T08:00:00Z',
		answered_at: null,
		reminded: false,
		undo_until: null,
		can_change: false,
		...changes
	};
}

const answered = (changes: Partial<Question> = {}) =>
	question({ state: 'answered', answer: 'yes', can_change: true, ...changes });

function wish(changes: Partial<Wish> = {}): Wish {
	return {
		id: 7,
		status: 'searching',
		status_message: null,
		language: 'de',
		book: null,
		series: null,
		edition_id: null,
		parent_id: null,
		quality_profile_id: null,
		requested_by: 'mara',
		last_searched_at: null,
		fulfilled_at: null,
		created_at: '2026-11-20T08:00:00Z',
		updated_at: '2026-11-24T08:00:00Z',
		actions: [],
		volumes: [],
		replaces: null,
		question: null,
		...changes
	};
}

const unabridged: FactSource = {
	runtime_minutes: 840,
	language: 'de',
	abridged: false,
	kind: 'reading'
};

const de = (key: MessageKey, params?: Params) => translate('de', key, params);

describe('the question a book shows', () => {
	it('is the question of the own request, open or answered while it can change', () => {
		const open = question();
		expect(bookQuestion({ own: wish({ question: open }), stored: null, ownFresh: true })).toBe(
			open
		);
		const thanked = answered();
		expect(bookQuestion({ own: wish({ question: thanked }), stored: null, ownFresh: true })).toBe(
			thanked
		);
		// An answer that can no longer change is no news on the book.
		const settled = answered({ can_change: false });
		expect(
			bookQuestion({ own: wish({ question: settled }), stored: null, ownFresh: true })
		).toBeNull();
		expect(bookQuestion({ own: wish(), stored: null, ownFresh: true })).toBeNull();
	});

	it('takes what this tab did since the request was loaded, until it is loaded again', () => {
		const loaded = question();
		const thanked = answered();
		// "Rückgängig" in the toast, or an answer on a card: the store is newer.
		expect(
			bookQuestion({ own: wish({ question: loaded }), stored: thanked, ownFresh: false })
		).toBe(thanked);
		// Loaded again since: the request says what is true now.
		expect(bookQuestion({ own: wish({ question: loaded }), stored: thanked, ownFresh: true })).toBe(
			loaded
		);
	});

	it('never takes a question of another request from the store', () => {
		// An old "Geht gerade nicht" about the same book, while a new request is open.
		const old = question({ id: 12, wish_id: 3, request_id: 3, reason: 'not_possible' });
		expect(bookQuestion({ own: wish(), stored: old, ownFresh: false })).toBeNull();
		// A volume's question belongs to its series request too.
		const volume = question({ wish_id: 71, request_id: 7 });
		expect(bookQuestion({ own: wish(), stored: volume, ownFresh: false })).toBe(volume);
	});

	it('finds the question in the store when the request is not on the book any more', () => {
		// "Geht gerade nicht" turned it down; a "no" ended it; "Ja, jetzt hören" took another book.
		const kept = question({ reason: 'not_possible' });
		expect(bookQuestion({ own: null, stored: kept, ownFresh: true })).toBe(kept);
		const ended = answered({ reason: 'not_released', answer: 'no' });
		expect(bookQuestion({ own: null, stored: ended, ownFresh: true })).toBe(ended);
		expect(
			bookQuestion({ own: null, stored: answered({ can_change: false }), ownFresh: true })
		).toBeNull();
		expect(bookQuestion({ own: null, stored: null, ownFresh: false })).toBeNull();
	});

	it('tells the actions whether it waits and what was answered', () => {
		expect(asBookQuestion(question())).toEqual({
			reason: 'abridged_only',
			open: true,
			answer: null,
			canChange: false
		});
		expect(asBookQuestion(answered({ answer: 'no' }))).toEqual({
			reason: 'abridged_only',
			open: false,
			answer: 'no',
			canChange: true
		});
	});
});

describe('the facts of what a question offers', () => {
	const edition: Edition = {
		id: 4,
		asin: 'B0DRAMA001',
		title: 'Der Schwarm',
		subtitle: null,
		language: 'de',
		abridged: null,
		kind: 'audio_drama',
		narrators: [],
		runtime_minutes: 130,
		release_date: null,
		publisher: null,
		cover_url: null
	};

	it('are those of the offered edition', () => {
		const facts = offerFacts(
			question({ reason: 'audio_drama_only', offer_edition: edition }),
			unabridged
		);
		expect(factPills(facts, de)).toEqual(['2 Std.', 'Deutsch', 'Hörspiel']);
	});

	it('say the abridged version and its length, never the length of the whole book', () => {
		const asked = question({ params: { runtime_minutes: 380 } });
		expect(factPills(offerFacts(asked, unabridged), de)).toEqual(['6 Std.', 'Deutsch', 'Gekürzt']);
		expect(factPills(offerFacts(question(), unabridged), de)).toEqual(['Deutsch', 'Gekürzt']);
	});

	it('say the other language, and for a book of the library only that', () => {
		const other = question({ reason: 'other_language', params: { language: 'en' } });
		expect(factPills(offerFacts(other, unabridged), de)).toEqual(['Englisch', 'Ungekürzt']);
		const library = question({ reason: 'in_library', params: { language: 'en' } });
		expect(factPills(offerFacts(library, unabridged), de)).toEqual(['Englisch']);
	});

	it('say a radio play without an edition, and the book itself where nothing else is offered', () => {
		const drama = question({ reason: 'audio_drama_only' });
		expect(factPills(offerFacts(drama, unabridged), de)).toEqual(['Deutsch', 'Hörspiel']);
		for (const reason of [
			'not_released',
			'long_not_found',
			'own_question',
			'not_possible'
		] as const) {
			expect(offerFacts(question({ reason }), unabridged)).toBe(unabridged);
		}
	});
});

describe('the wish an answer was about', () => {
	it('is the request, or the volume of a series request', () => {
		const request = wish();
		expect(askedWish(request, { wish_id: 7 })).toBe(request);
		const volume = wish({ id: 71, parent_id: 8 });
		const series = wish({ id: 8, volumes: [volume] });
		expect(askedWish(series, { wish_id: 71 })).toBe(volume);
		expect(askedWish(series, { wish_id: 99 })).toBeNull();
	});
});

describe('whether the covers say "Frage an dich" after a reload', () => {
	it('follows the question of the request and of its volumes', () => {
		expect(asksAbout(wish({ question: question() }), null)).toBe(true);
		expect(asksAbout(wish({ question: answered() }), { asks_you: true })).toBe(false);
		const series = wish({ volumes: [wish({ id: 71, parent_id: 7, question: question() })] });
		expect(asksAbout(series, null)).toBe(true);
	});

	it('keeps a question about the series of a volume, which only the hit knows', () => {
		const volume = wish({ id: 71, parent_id: 8 });
		expect(asksAbout(volume, { asks_you: true })).toBe(true);
		expect(asksAbout(volume, { asks_you: false })).toBe(false);
		expect(asksAbout(volume, null)).toBe(false);
	});
});

describe('the sentence after a "no" that kept the request searching', () => {
	const no = (changes: Partial<Question> = {}) =>
		question({ state: 'answered', answer: 'no', can_change: false, ...changes });

	it('asks for the answers only of a request that searches on and brings none along', () => {
		for (const status of ['pending', 'searching', 'not_found'] as const) {
			expect(asksForAnswers(wish({ status }))).toBe(true);
		}
		for (const status of [
			'awaiting_approval',
			'downloading',
			'importing',
			'fulfilled',
			'cancelled'
		] as const) {
			expect(asksForAnswers(wish({ status }))).toBe(false);
		}
		// A question waits, or the request brings its newest answer: nothing to ask for.
		expect(asksForAnswers(wish({ status: 'not_found', question: question() }))).toBe(false);
		expect(asksForAnswers(wish({ status: 'searching', question: no() }))).toBe(false);
		expect(asksForAnswers(null)).toBe(false);
	});

	it('takes the newest answer about the request itself', () => {
		const older = no({ id: 12 });
		const newer = question({ id: 30, state: 'answered', answer: 'yes' });
		const volume = no({ id: 40, wish_id: 71 });
		expect(newestAnswer([newer, older, volume], 7)).toBe(newer);
		expect(newestAnswer([older, newer], 7)).toBe(newer);
		expect(newestAnswer([volume], 7)).toBeNull();
		expect(newestAnswer([], 7)).toBeNull();
	});

	it('speaks of the newest answer when it was "no"', () => {
		const declined = no({ id: 31 });
		expect(answerBefore(wish({ status: 'not_found' }), declined)).toBe(declined);
		// The request brings it along while a search runs.
		expect(answerBefore(wish({ status: 'searching', question: declined }), null)).toBe(declined);
		// Its words: "Die ungekürzte Fassung gibt es noch nicht." (`questions.*.later`).
		expect(laterWords(declined)).not.toBeNull();
		// A yes since then, or a yes at all: nothing to say.
		const yes = question({ id: 35, state: 'answered', answer: 'yes' });
		expect(answerBefore(wish({ status: 'searching', question: yes }), declined)).toBeNull();
		expect(answerBefore(wish({ status: 'pending' }), yes)).toBeNull();
	});

	it('says nothing while a question waits, once the request stopped searching, or for another', () => {
		const declined = no();
		expect(
			answerBefore(wish({ status: 'not_found', question: question({ id: 40 }) }), declined)
		).toBeNull();
		expect(answerBefore(wish({ status: 'downloading' }), declined)).toBeNull();
		expect(answerBefore(wish({ status: 'not_found' }), no({ wish_id: 71 }))).toBeNull();
		expect(answerBefore(null, declined)).toBeNull();
		expect(answerBefore(wish({ status: 'not_found' }), null)).toBeNull();
	});
});
