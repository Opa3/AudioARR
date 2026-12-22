/** A question of a request in words, in the language of whoever reads it. The same sentences
 *  as the push and mail of the backend (`core/question_words.py`). */
import type { Question, QuestionReason } from '#lib/api/questions.ts';
import { i18n, t, type MessageKey } from '#lib/i18n/index.svelte.ts';
import type { Params } from '#lib/i18n/translate.ts';

export type QuestionPart = 'pill' | 'yes' | 'no' | 'thanksYes' | 'thanksNo';

const SPOKEN = new Set(['de', 'en']);

function language(code: unknown): 'de' | 'en' | null {
	return typeof code === 'string' && SPOKEN.has(code) ? (code as 'de' | 'en') : null;
}

function dateWords(iso: string): string {
	const day = new Date(`${iso.slice(0, 10)}T12:00:00Z`);
	if (Number.isNaN(day.getTime())) return iso;
	return new Intl.DateTimeFormat(i18n.locale, {
		day: 'numeric',
		month: 'long',
		year: 'numeric',
		timeZone: 'UTC'
	}).format(day);
}

/** The placeholders of the texts in `questions.*.ts`. */
export function questionValues(question: Question): Params {
	const { params } = question;
	const offered = language(params.language);
	const wanted = language(params.wanted_language);
	const minutes = typeof params.runtime_minutes === 'number' ? params.runtime_minutes : 0;
	return {
		title: String(params.title ?? question.offer?.title ?? question.title),
		text: question.text ?? '',
		hours: Math.max(1, Math.round(minutes / 60)),
		days: typeof params.days === 'number' ? params.days : 30,
		date: params.release_date ? dateWords(params.release_date) : '',
		offeredName: offered ? t(`questions.language.${offered}`) : '',
		offered: offered ? t(`questions.adjective.${offered}`) : '',
		wantedName: wanted ? t(`questions.language.${wanted}`) : '',
		wanted: wanted ? t(`questions.adjective.${wanted}`) : ''
	};
}

/** Pill, button or thanks of a question. */
export function questionPart(question: Question, part: QuestionPart): string {
	return t(`questions.${question.reason}.${part}` as MessageKey, questionValues(question));
}

/** The question itself: an admin's own words as they are, else worded from the facts. */
export function questionText(question: Question): string {
	const values = questionValues(question);
	const { reason, params } = question;
	if (reason === 'own_question' || reason === 'not_possible') {
		if (!question.text && reason === 'not_possible') return t('questions.not_possible.textPlain');
		return t(`questions.${reason}.text`, values);
	}
	if (question.text) return question.text;
	if (reason === 'abridged_only' && !params.runtime_minutes) {
		return t('questions.abridged_only.textPlain');
	}
	if (reason === 'in_library' && (params.same_language || !language(params.language))) {
		return t('questions.in_library.textSame', values);
	}
	return t(`questions.${reason}.text` as MessageKey, values);
}

/** Who asks, never by name. */
export function askedBy(question: Question): string {
	return t(question.asked_by === 'admin' ? 'questions.adminAsks' : 'questions.audioarrAsks');
}

/** The reasons whose "no" keeps the search going. */
const SEARCHES_ON: ReadonlySet<QuestionReason> = new Set([
	'abridged_only',
	'other_language',
	'in_library',
	'other_narrator',
	'collection_only'
]);

/** After a "no": what is still missing while AudioARR searches on, such as "Die ungekürzte
 *  Fassung gibt es noch nicht." `null` for reasons whose "no" ends the request or changes
 *  nothing. */
export function laterWords(question: Question): string | null {
	if (!SEARCHES_ON.has(question.reason)) return null;
	return t(`questions.${question.reason}.later` as MessageKey, questionValues(question));
}

/** The answer in words, for the admin area: the person's own words, else the button chosen.
 *  `null` while there is no answer. */
export function answerWords(question: Question): string | null {
	if (!question.answer) return null;
	if (question.answer_text) return t('questions.admin.answerText', { text: question.answer_text });
	return questionPart(question, question.answer);
}
