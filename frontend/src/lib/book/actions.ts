import type { QuestionAnswer, QuestionReason } from '#lib/api/questions.ts';
import type { MessageKey, Params } from '#lib/i18n/translate.ts';
import { requestHint, type Standing } from '#lib/portal/state.ts';

/*
 * What a book offers the person who looks at it, by where it stands (portal prototype "Buch als
 * Bühne", docs/oberflaeche.md#request-app-nutzer): one light button, and around it at most a
 * sentence, "Für später merken", "Anfrage zurückziehen" and the fold "Sprache und Fassung
 * wählen". Both shells of the book (sheet and page) show the same.
 */

/** One sentence under the actions: a text of the app, or one that is in words already. */
export type Sentence = { key: MessageKey; params?: Params } | { text: string };

type Translate = (key: MessageKey, params?: Params) => string;

/** The sentence as the person reads it. */
export function sentenceText(sentence: Sentence, translate: Translate): string {
	return 'text' in sentence ? sentence.text : translate(sentence.key, sentence.params);
}

/**
 * What stands where the light button stands:
 * - `request`: "Anfragen", or "Anfragen, sobald es erscheint" for a book not out yet;
 * - `busy`: the same button with a spinner while the request is on its way;
 * - `requested`: "Angefragt", a button that does nothing;
 * - `listen`: "Jetzt hören", into Audiobookshelf;
 * - `unlock`: "Freischalten", for a book of the library the own account in Audiobookshelf does
 *   not show yet (each person sees only their books there);
 * - `unlocking`: the same button with a spinner while unlocking is on its way;
 * - `state`: the state word, for someone else's request, a ready book without a link, or a
 *   question whose words are not loaded yet;
 * - `answer`: the question of AudioARR or an admin with its two answers (`ask`): the light
 *   button carries the yes label, a ghost button under it the no label;
 * - `none`: nothing, for someone who may not request.
 */
export type CtaKind =
	| 'request'
	| 'busy'
	| 'requested'
	| 'listen'
	| 'unlock'
	| 'unlocking'
	| 'state'
	| 'answer'
	| 'none';

/**
 * A question about the person's own request (`WishOut.question`, or for "Geht gerade nicht",
 * whose request ended, the open own question about this book): open, or answered with an answer
 * that can still change (`can_change`).
 */
export interface BookQuestion {
	reason: QuestionReason;
	/** Waits for the answer. */
	open: boolean;
	answer: QuestionAnswer | null;
	/** The answer can still be changed or taken back. */
	canChange: boolean;
}

export interface BookSituation {
	/** Where the book stands for this person (`portalState`); null: no request, not there. */
	standing: Standing | null;
	/** The open request is the person's own (`WishRef.mine`, or a request loaded by its id). */
	mine: boolean;
	/** A link to the book in Audiobookshelf is known. */
	listen: boolean;
	/**
	 * In the library, but the own account in Audiobookshelf does not show it (`locked`, and not
	 * unlocked in this tab): "Freischalten" for those who may request.
	 */
	locked: boolean;
	/** "Freischalten" is on its way. */
	unlocking: boolean;
	/** Unlocked in this tab: Audiobookshelf may take a minute to show it. */
	unlocked: boolean;
	/** The release day in words while the book is not out yet, else null. */
	releaseDate: string | null;
	/** Announced without a release day yet (`isUndated`); `releaseDate` is null then. */
	releaseOpen?: boolean;
	/** May request books (permission `request`); "Für später merken" goes with it. */
	mayRequest: boolean;
	/** The own request can be withdrawn now (its `actions` contain `cancel`). */
	withdrawable: boolean;
	/** "Anfragen" is on its way. */
	busy: boolean;
	/** The own request's message switch (`WishOut.notify_me`); null while unknown. */
	notify: boolean | null;
	/** What went wrong the last time (failed, offline, a limit): said instead of the hint. */
	problem: Sentence | null;
	/** The own question about this book, if there is one (always the person's own). */
	question: BookQuestion | null;
	/** `own_question`: "Antworten" opened the text field. */
	writing: boolean;
	/** The answer on its way. */
	answering: QuestionAnswer | null;
	/**
	 * After a "no" that kept the request searching, what is still missing (`laterWords`, "Die
	 * ungekürzte Fassung gibt es noch nicht."): the hint under "Angefragt" starts with it. Null
	 * otherwise; the thanks go first while the answer can still change.
	 */
	later: string | null;
}

/** The question block with its two answers. */
export interface QuestionAsk {
	/**
	 * What the light button says: the yes label of the question (`yes`), or "Antwort schicken"
	 * under the open text field of `own_question` (`send`).
	 */
	light: 'yes' | 'send';
	/** The text field of `own_question` shows ("Deine Antwort"). */
	field: boolean;
	/** The answer on its way: a spinner on its button, both buttons wait. */
	busy: QuestionAnswer | null;
}

export interface BookActions {
	cta: CtaKind;
	/**
	 * The words on the light button and on the link "Jetzt hören"; null where neither stands.
	 * While the request or unlocking is on its way they stay under the spinner, which says "Wird
	 * angefragt" or "Wird freigeschaltet".
	 */
	label: MessageKey | null;
	/** The sentences under the actions, in order, said as one. */
	hint: Sentence[];
	/** "Für später merken" / "Gemerkt". */
	save: boolean;
	/** "Anfrage zurückziehen". */
	withdraw: boolean;
	/** "Sprache und Fassung wählen". */
	fold: boolean;
	/** The four steps "So geht es weiter" / "So weit ist es" / "Wir brauchen deine Antwort". */
	journey: boolean;
	/** The question with its answers, for `cta: 'answer'`. */
	ask: QuestionAsk | null;
	/**
	 * Just answered: "Danke!" and the thanks for this answer stand in place of the hint, with
	 * "Antwort ändern" next to them (`change`).
	 */
	thanks: QuestionAnswer | null;
	/** "Antwort ändern": the answer can still be changed. */
	change: boolean;
	/**
	 * The facts (pills and list) show what the question offers (`offer_edition`), not the book's
	 * own: while it is open, and after its yes, which asks for that.
	 */
	offer: boolean;
}

/**
 * The state a book is in for its actions: null when there is none, and when a request ended
 * (not possible, no longer requested). Books carry only open requests, and the person may ask
 * again once one ended.
 */
export function openStanding(standing: Standing | null): Standing | null {
	return standing?.step === null ? null : standing;
}

const NOTHING: BookActions = {
	cta: 'none',
	label: null,
	hint: [],
	save: false,
	withdraw: false,
	fold: false,
	journey: false,
	ask: null,
	thanks: null,
	change: false,
	offer: false
};

/** The sentence under "Anfragen": what happens next, or the day an announced book comes out. */
function askHint(releaseDate: string | null, releaseOpen: boolean): Sentence[] {
	if (releaseOpen) return [{ key: 'portal.book.releaseOpen' }];
	return releaseDate
		? [{ key: 'portal.book.releaseOn', params: { date: releaseDate } }]
		: [{ key: 'portal.book.requestHint' }];
}

/**
 * The sentences under "Angefragt": where it stands, true to the request's message switch. After a
 * "no" that kept it searching, what is still missing takes the place of "Noch nicht gefunden."
 * (prototype-spec §5.3); a day of release stays the day of release.
 */
function requestedHint(
	standing: Standing,
	notify: boolean | null,
	later: string | null
): Sentence[] {
	const lead: Sentence[] =
		standing.state === 'release'
			? askHint(standing.params.date ? String(standing.params.date) : null, !standing.params.date)
			: later
				? [{ text: later }]
				: standing.state === 'not_found'
					? [{ key: 'portal.book.notFound' }]
					: [];
	const next = requestHint(standing, { notify });
	return next ? [...lead, { key: next }] : lead;
}

/**
 * The sentence with "Jetzt hören", and right after unlocking that Audiobookshelf may take a
 * minute; without a link only the latter.
 */
function readyHint(listen: boolean, unlocked: boolean): Sentence[] {
	if (listen) return [{ key: unlocked ? 'portal.book.unlockedHint' : 'portal.hint.ready' }];
	return unlocked ? [{ key: 'portal.book.unlocked' }] : [];
}

function withProblem(actions: BookActions, problem: Sentence | null): BookActions {
	return problem ? { ...actions, hint: [problem] } : actions;
}

/**
 * An open question: its block, the yes label on the light button, the no label as a ghost
 * button under it; nothing else (prototype-spec §5.3). "Geht gerade nicht" ended the request:
 * no steps, as "dann geht es weiter" would not be true.
 */
function askActions(situation: BookSituation, question: BookQuestion): BookActions {
	const field = question.reason === 'own_question' && situation.writing;
	const busy = situation.answering;
	const actions: BookActions = {
		...NOTHING,
		cta: 'answer',
		ask: { light: field ? 'send' : 'yes', field, busy },
		offer: true,
		journey: question.reason !== 'not_possible'
	};
	return busy ? actions : withProblem(actions, situation.problem);
}

/**
 * Just answered, while the answer can still change: "Danke!" and its thanks in place of the
 * hint, and "Antwort ändern"; then what the request now is says the rest. A problem goes first,
 * and once the person acts again (asks, unlocks) the answer is no news any more.
 */
function withThanks(actions: BookActions, situation: BookSituation): BookActions {
	const { question, problem } = situation;
	if (!question || question.open || question.answer === null || !question.canChange) {
		return actions;
	}
	if (problem || actions.cta === 'busy' || actions.cta === 'unlocking') return actions;
	return { ...actions, hint: [], thanks: question.answer, change: true };
}

/** What the book offers in this situation (prototype-spec §5.3). */
export function bookActions(situation: BookSituation): BookActions {
	// A question goes before everything, also before a request that ended ("Geht gerade nicht").
	if (situation.question?.open) return askActions(situation, situation.question);
	const actions = withThanks(statusActions(situation), situation);
	// After the yes the request is for what the question offered (prototype): the facts say so.
	return situation.question?.answer === 'yes' ? { ...actions, offer: true } : actions;
}

/** What the book offers by where it stands, without an open question. */
function statusActions(situation: BookSituation): BookActions {
	const standing = openStanding(situation.standing);
	const { mine, mayRequest, problem } = situation;

	if (standing === null) {
		if (!mayRequest) return NOTHING;
		const asking: BookActions = {
			...NOTHING,
			cta: situation.busy ? 'busy' : 'request',
			label:
				situation.releaseDate || situation.releaseOpen
					? 'portal.book.requestOnRelease'
					: 'portal.book.request',
			hint: askHint(situation.releaseDate, situation.releaseOpen ?? false),
			save: true,
			withdraw: false,
			fold: true,
			journey: true
		};
		return situation.busy ? asking : withProblem(asking, problem);
	}

	if (standing.state === 'ready') {
		if (situation.locked && mayRequest) {
			// There, but not in the own app yet: one tap unlocks it, for good (no undo).
			const unlock: BookActions = {
				...NOTHING,
				cta: situation.unlocking ? 'unlocking' : 'unlock',
				label: 'portal.book.unlock',
				hint: [{ key: 'portal.book.unlockHint' }],
				journey: true
			};
			return situation.unlocking ? unlock : withProblem(unlock, problem);
		}
		// Locked without the right to request: the word, never a link the account cannot open.
		const listen = situation.listen && !situation.locked;
		return withProblem(
			{
				...NOTHING,
				cta: listen ? 'listen' : 'state',
				label: listen ? 'portal.listen' : null,
				hint: readyHint(listen, situation.unlocked),
				journey: true
			},
			problem
		);
	}

	if (!mine) {
		// Someone else asked for it: nothing to do but to keep it in mind.
		return withProblem(
			{
				...NOTHING,
				cta: 'state',
				hint: [{ key: 'portal.book.othersRequest' }],
				save: mayRequest,
				journey: true
			},
			problem
		);
	}

	if (standing.state === 'question') {
		// A question waits, but its words are not here yet: the word "Frage an dich" until they are.
		return { ...NOTHING, cta: 'state', journey: true };
	}

	return withProblem(
		{
			...NOTHING,
			cta: 'requested',
			label: 'portal.book.requested',
			hint: requestedHint(standing, situation.notify, situation.later),
			withdraw: situation.withdrawable,
			journey: true
		},
		problem
	);
}
