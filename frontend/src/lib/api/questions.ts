import type { BookSummary } from './catalog';
import { apiRequest } from './client';
import type { Edition, Wish } from './wishes';

/** Shapes follow backend/src/audioarr/api/v1/questions.py (questions instead of rejections). */

/** The first five AudioARR asks by itself, the others an admin picks instead of rejecting. */
export type QuestionReason =
	| 'abridged_only'
	| 'other_language'
	| 'not_released'
	| 'in_library'
	| 'long_not_found'
	| 'audio_drama_only'
	| 'other_narrator'
	| 'collection_only'
	| 'own_question'
	| 'not_possible';

export const adminReasons: readonly QuestionReason[] = [
	'audio_drama_only',
	'other_narrator',
	'collection_only',
	'own_question',
	'not_possible'
];

export type QuestionState = 'open' | 'answered' | 'withdrawn' | 'obsolete';

/** The two buttons: `yes` the first (light) one, `no` the second. */
export type QuestionAnswer = 'yes' | 'no';

/** Facts for the wording; every key is optional. */
export interface QuestionParams {
	/** `abridged_only`: length of the abridged version. */
	runtime_minutes?: number;
	/** Language of what "yes" offers (`de` | `en`). */
	language?: string;
	/** Language of the request. */
	wanted_language?: string;
	/** `in_library`: the offered book is in the same language as the request. */
	same_language?: boolean;
	/** `not_released`: ISO date. */
	release_date?: string;
	/** `long_not_found`: days searched. */
	days?: number;
	/** Title of the offered book (another language, the library, the collection). */
	title?: string;
	/** `other_narrator`: the narrator asked for, and the one offered. */
	narrator?: string;
	offer_narrator?: string;
	[key: string]: unknown;
}

export interface Question {
	id: number;
	/** The wish asked about: the request, or one volume of a series request. */
	wish_id: number;
	/** The request the person sees (the series for a volume). */
	request_id: number;
	reason: QuestionReason;
	/** `obsolete` also for an open question whose reason went away. */
	state: QuestionState;
	/** Never a name: "Ein Admin fragt". */
	asked_by: 'admin' | 'audioarr';
	/** Only for whoever manages requests. */
	asked_by_login: string | null;
	/** An admin's own words, shown as they are. `null`: word it from `reason` and `params`. */
	text: string | null;
	params: QuestionParams;
	/** Book title or series name. */
	title: string;
	book: BookSummary | null;
	/** What "yes" switches the request to. */
	offer: BookSummary | null;
	/** What "yes" pins: the audio drama or another narration. */
	offer_edition: Edition | null;
	answer: QuestionAnswer | null;
	answer_text: string | null;
	asked_at: string;
	answered_at: string | null;
	reminded: boolean;
	/** Until then offer "Rückgängig" right after the answer. */
	undo_until: string | null;
	/** The answer can still be changed or taken back. */
	can_change: boolean;
}

export interface Answered {
	question: Question;
	/** The request as it is after the answer. */
	wish: Wish;
}

export interface QuestionFilter {
	state?: 'open' | 'answered' | 'all';
	/** About this request and its volumes. */
	wish_id?: number;
	/** Only the own requests, also for people who see everyone's. */
	mine?: boolean;
}

export function listQuestions(filter: QuestionFilter = {}): Promise<Question[]> {
	const params = new URLSearchParams();
	if (filter.state) params.set('state', filter.state);
	if (filter.wish_id !== undefined) params.set('wish_id', String(filter.wish_id));
	if (filter.mine) params.set('mine', 'true');
	const query = params.toString();
	return apiRequest<Question[]>(`/questions${query ? `?${query}` : ''}`);
}

export function getQuestion(id: number): Promise<Question> {
	return apiRequest<Question>(`/questions/${id}`);
}

/** Answer; `text`: own words, needed for "Antworten" on a question in an admin's words. */
export function answerQuestion(
	id: number,
	answer: QuestionAnswer,
	text: string | null = null
): Promise<Answered> {
	return apiRequest<Answered>(`/questions/${id}/answer`, {
		method: 'POST',
		json: { answer, text }
	});
}

/** Answer again: the first answer is taken back, the new one applies. */
export function changeAnswer(
	id: number,
	answer: QuestionAnswer,
	text: string | null = null
): Promise<Answered> {
	return apiRequest<Answered>(`/questions/${id}/answer`, {
		method: 'PUT',
		json: { answer, text }
	});
}

/** "Rückgängig": the request is as before, the question open again. */
export function undoAnswer(id: number): Promise<Answered> {
	return apiRequest<Answered>(`/questions/${id}/answer`, { method: 'DELETE' });
}

// --- Whoever manages requests ---------------------------------------------------------------

export interface AskBody {
	wish_id: number;
	reason: QuestionReason;
	text?: string | null;
	offer_book_id?: number | null;
	offer_edition_id?: number | null;
	/** An edition from the catalog search, e.g. the collection. */
	offer_edition_asin?: string | null;
}

/** "Nachfragen" instead of "Ablehnen", while the wish waits for approval. */
export function askQuestion(body: AskBody): Promise<Question> {
	return apiRequest<Question>('/questions', { method: 'POST', json: body });
}

export interface AskManyResult {
	done: number[];
	failed: { wish_id: number; message: string }[];
}

export function askMany(
	ids: number[],
	reason: 'own_question' | 'not_possible',
	text: string | null
): Promise<AskManyResult> {
	return apiRequest<AskManyResult>('/questions/bulk', {
		method: 'POST',
		json: { ids, reason, text }
	});
}

/** New words for an open question; `null` lets the app word it again. */
export function editQuestion(id: number, text: string | null): Promise<Question> {
	return apiRequest<Question>(`/questions/${id}`, { method: 'PATCH', json: { text } });
}

/** Take an open question back; taking back "Geht gerade nicht" lets the wish wait again. */
export function withdrawQuestion(id: number): Promise<Question> {
	return apiRequest<Question>(`/questions/${id}`, { method: 'DELETE' });
}
