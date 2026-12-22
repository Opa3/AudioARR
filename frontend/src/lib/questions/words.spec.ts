import { describe, expect, it } from 'vitest';
import type { Question } from '#lib/api/questions.ts';
import { i18n } from '#lib/i18n/index.svelte.ts';
import { answerWords, laterWords, questionPart, questionText } from './words';

function question(change: Partial<Question>): Question {
	return {
		id: 1,
		wish_id: 2,
		request_id: 2,
		reason: 'own_question',
		state: 'open',
		asked_by: 'admin',
		asked_by_login: null,
		text: null,
		params: {},
		title: 'Project Hail Mary',
		book: null,
		offer: null,
		offer_edition: null,
		answer: null,
		answer_text: null,
		asked_at: '2026-11-24T10:00:00Z',
		answered_at: null,
		reminded: false,
		undo_until: null,
		can_change: false,
		...change
	};
}

describe('questions in words', () => {
	it('words them from the facts', () => {
		i18n.locale = 'de';
		expect(
			questionText(question({ reason: 'abridged_only', params: { runtime_minutes: 360 } }))
		).toBe(
			'Ungekürzt gibt es das Hörbuch noch nicht. Ist die gekürzte Fassung (6 Std.) auch okay?'
		);
		expect(
			questionText(
				question({ reason: 'other_language', params: { language: 'en', wanted_language: 'de' } })
			)
		).toBe('Auf Deutsch gibt es das Hörbuch noch nicht. Ist die englische Lesung auch okay?');
		expect(
			questionText(question({ reason: 'not_released', params: { release_date: '2027-03-12' } }))
		).toBe('Die neue Lesung erscheint erst am 12. März 2027. Sollen wir sie dann holen?');
		expect(
			questionPart(question({ reason: 'other_language', params: { language: 'en' } }), 'yes')
		).toBe('Ja, auf Englisch');
	});

	it('keeps the words of an admin', () => {
		i18n.locale = 'de';
		expect(questionText(question({ text: 'Auch gekürzt?' }))).toBe(
			'Ein Admin fragt: „Auch gekürzt?“'
		);
		expect(questionText(question({ reason: 'not_possible' }))).toBe(
			'Ein Admin schreibt: Das geht gerade leider nicht.'
		);
		expect(
			questionText(question({ reason: 'audio_drama_only', text: 'Nur als Hörspiel da.' }))
		).toBe('Nur als Hörspiel da.');
	});

	it('speaks English', () => {
		i18n.locale = 'en';
		expect(
			questionText(
				question({ reason: 'in_library', params: { title: 'Der Astronaut', language: 'de' } })
			)
		).toBe(
			'The book is already in Audiobookshelf in German, as “Der Astronaut”. Is that enough for you?'
		);
		i18n.locale = 'de';
	});

	it('words the answer for the admin area', () => {
		i18n.locale = 'de';
		expect(answerWords(question({}))).toBeNull();
		expect(
			answerWords(question({ answer: 'yes', answer_text: 'Gern als Hörspiel', state: 'answered' }))
		).toBe('„Gern als Hörspiel“');
		expect(answerWords(question({ answer: 'no', state: 'answered' }))).toBe('Ist mir egal');
		expect(
			answerWords(question({ reason: 'abridged_only', answer: 'yes', state: 'answered' }))
		).toBe('Ja, gekürzt');
	});

	it('says what is still missing after a no that keeps searching', () => {
		i18n.locale = 'de';
		expect(laterWords(question({ reason: 'abridged_only' }))).toBe(
			'Die ungekürzte Fassung gibt es noch nicht.'
		);
		expect(
			laterWords(
				question({ reason: 'other_language', params: { language: 'en', wanted_language: 'de' } })
			)
		).toBe('Die deutsche Lesung gibt es noch nicht.');
		// A "no" that ends the request leaves nothing to wait for.
		expect(laterWords(question({ reason: 'not_released' }))).toBeNull();
		expect(laterWords(question({ reason: 'own_question' }))).toBeNull();
		i18n.locale = 'en';
		expect(laterWords(question({ reason: 'abridged_only' }))).toBe(
			'The unabridged version is not out yet.'
		);
		i18n.locale = 'de';
	});
});
