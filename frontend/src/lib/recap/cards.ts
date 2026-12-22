import type { WishRef, WishStatus } from '#lib/api/catalog.ts';
import type { Question } from '#lib/api/questions.ts';
import type { RecapItem, RecapKind } from '#lib/api/recap.ts';
import { journey, type JourneyStepState } from '#lib/book/journey.ts';
import type { Locale, MessageKey, Params } from '#lib/i18n/translate.ts';
import { thankYou } from '#lib/mine/thanks.ts';
import { portalState, type Dot, type StateInput } from '#lib/portal/state.ts';
import { laterWords, questionPart, questionText } from '#lib/questions/words.ts';
import { readyText } from './day.ts';
import type { CardTiming } from './timing.ts';

/*
 * What a card of "Seit deinem letzten Besuch" says and offers (prototype-spec §10.3): the
 * circle's caption, the state word with its dot, the text, the buttons and the four-part bar,
 * from the item as the server sent it and what this tab learnt since (an answer, a request made
 * from an offer, a request withdrawn). The circles and the story read the same cards, so that a
 * circle says what its card says.
 */

type Translate = (key: MessageKey, params?: Params) => string;

export type CardKind =
	| 'ready'
	| 'question'
	| 'answered'
	| 'progress'
	| 'not_found'
	| 'offer'
	| 'requested'
	| 'withdrawn';

/** A button (or the link "Jetzt hören") of a card, in the order they stand. */
export type CardAction =
	/** The light link "Jetzt hören", into Audiobookshelf in a new tab. */
	| { kind: 'listen'; href: string }
	/** The light first answer; for an admin's own question "Antworten", which opens the field. */
	| { kind: 'yes'; label: string }
	/** The second answer (ghost). */
	| { kind: 'no'; label: string }
	/** "Antwort ändern" (ghost), while the answer can still be changed. */
	| { kind: 'change' }
	/** "Anfragen" (light). */
	| { kind: 'request' }
	/** "Nein, danke" (ghost). */
	| { kind: 'dismiss' }
	/** "Rückgängig" (ghost), right after "Anfragen". */
	| { kind: 'undo' };

export interface CardText {
	/** Bold before the text: "Danke!", "Angefragt.", "Schon angefragt."; null for none. */
	lead: string | null;
	text: string;
}

export interface StoryCard {
	key: string;
	kind: CardKind;
	item: RecapItem;
	title: string;
	cover: string | null;
	/** The circle's caption. */
	caption: string;
	/** The state word above the title, and its dot. */
	word: string;
	dot: Dot;
	text: CardText;
	actions: CardAction[];
	/** The four parts of the bar, or null for none. */
	bar: JourneyStepState[] | null;
	/** It waits for the person: an open question, an offer not requested yet. */
	asks: boolean;
	/** The question as shown (open or answered), for answering it. */
	question: Question | null;
	/** The request made from an offer. */
	requested: WishRef | null;
}

export interface CardInput {
	item: RecapItem;
	/** The item's question as this tab knows it (an answer given here goes before the server's). */
	question: Question | null;
	/** An offer: the own open request for its book, made here or known to this tab. */
	requested: WishRef | null;
	/** "Anfragen" happened on this card in this tab: "Angefragt." with "Rückgängig". */
	justRequested: boolean;
	/** The person withdrew the item's request in this tab. */
	withdrawn: boolean;
	/** New requests of the person wait for an admin (`Me.requires_approval`, true while unknown). */
	approval: boolean;
	now: Date | number;
	locale: Locale;
	translate: Translate;
	/** The person's time zone; the browser's when left out. */
	timeZone?: string;
}

/** Statuses in which a request is no longer open: an offer of its book can be requested again. */
const ENDED: ReadonlySet<WishStatus> = new Set(['cancelled', 'rejected', 'fulfilled']);

/**
 * The own open request for the book of an offer: made from its card in this tab (`made`, by
 * item key: "Angefragt." with "Rückgängig"), else what this tab knows of the book (`known`, by
 * edition ASIN: "Schon angefragt.").
 */
export function offerRequest(
	item: Pick<RecapItem, 'key' | 'book'>,
	made: ReadonlyMap<string, WishRef>,
	known: ReadonlyMap<string, WishRef | null>
): { requested: WishRef | null; justRequested: boolean } {
	const here = made.get(item.key);
	if (here) return { requested: here, justRequested: true };
	const asin = item.book?.asin ?? null;
	const wish = asin === null ? null : (known.get(asin) ?? null);
	const open = wish !== null && wish.mine !== false && !ENDED.has(wish.status);
	return { requested: open ? wish : null, justRequested: false };
}

/** The item's request was withdrawn in this tab (`withdrawnHere`). */
export function isWithdrawn(
	item: Pick<RecapItem, 'wish'>,
	withdrawn: ReadonlySet<number>
): boolean {
	return item.wish !== null && withdrawn.has(item.wish.id);
}

function bar(input: StateInput, locale: Locale, approval: boolean): JourneyStepState[] | null {
	const standing = portalState(input, locale);
	if (standing === null || standing.step === null) return null;
	return journey(standing, { approval }).steps.map((step) => step.state);
}

function kindOf(input: CardInput): CardKind {
	const { item, question } = input;
	if (item.kind === 'offer') return input.requested ? 'requested' : 'offer';
	if (input.withdrawn) return 'withdrawn';
	if (item.kind === 'question') return question?.answer ? 'answered' : 'question';
	return item.kind;
}

const CAPTION: Record<Exclude<CardKind, 'offer' | 'requested'>, MessageKey> = {
	ready: 'portal.state.ready',
	question: 'portal.state.question',
	answered: 'recap.state.answered',
	progress: 'portal.state.onTheWay',
	not_found: 'portal.state.notFound',
	withdrawn: 'recap.state.withdrawn'
};

const DOT: Record<CardKind, Dot> = {
	ready: 'ok',
	question: 'warn',
	answered: 'info',
	progress: 'info',
	not_found: 'info',
	offer: 'paper',
	requested: 'paper',
	withdrawn: 'paper'
};

/** "Neu von Marc-Uwe Kling", or "Neu für dich" for a book without an author. */
function offerWord(item: RecapItem, t: Translate): string {
	const author = item.book?.authors[0]?.name;
	return author ? t('recap.state.newFrom', { author }) : t('recap.state.newForYou');
}

function offerText(item: RecapItem, t: Translate): string {
	const requested = item.offer?.requested ?? '';
	const position = item.offer?.position ?? null;
	return position
		? t('recap.offer.volume', { requested, position })
		: t('recap.offer.book', { requested, title: item.book?.title ?? item.title });
}

interface Told {
	text: CardText;
	actions: CardAction[];
	bar: JourneyStepState[] | null;
}

function told(kind: CardKind, input: CardInput): Told {
	const { item, question, approval, locale, translate: t } = input;
	const plain = (text: string): CardText => ({ lead: null, text });
	const own = item.wish?.mine !== false;
	switch (kind) {
		case 'ready': {
			const href = item.progress?.library_url ?? null;
			return {
				text: plain(readyText(item.occurred_at, input.now, input)),
				actions: href ? [{ kind: 'listen', href }] : [],
				bar: null
			};
		}
		case 'question': {
			if (!question) return { text: plain(''), actions: [], bar: null };
			return {
				text: plain(questionText(question)),
				actions: own
					? [
							{ kind: 'yes', label: questionPart(question, 'yes') },
							{ kind: 'no', label: questionPart(question, 'no') }
						]
					: [],
				bar: null
			};
		}
		case 'answered': {
			if (!question?.answer) return { text: plain(''), actions: [], bar: null };
			const thanks = questionPart(question, question.answer === 'yes' ? 'thanksYes' : 'thanksNo');
			return {
				text: thankYou(thanks, t('portal.thanks')),
				actions: own && question.can_change ? [{ kind: 'change' }] : [],
				bar: null
			};
		}
		case 'progress':
			return {
				text: plain(t(approval ? 'recap.progress.approved' : 'recap.progress.text')),
				actions: [],
				bar: bar({ status: item.wish?.status, progress: item.progress }, locale, approval)
			};
		case 'not_found': {
			const later = question?.answer === 'no' ? laterWords(question) : null;
			return {
				text: plain(later ? t('recap.notFound.later', { later }) : t('recap.notFound.text')),
				actions: [],
				bar: bar({ status: item.wish?.status, progress: item.progress }, locale, approval)
			};
		}
		case 'offer':
			return {
				text: plain(offerText(item, t)),
				actions: [{ kind: 'request' }, { kind: 'dismiss' }],
				bar: null
			};
		case 'requested': {
			const status = input.requested?.status ?? null;
			return {
				text: {
					lead: t(input.justRequested ? 'recap.offer.requested' : 'recap.offer.requestedBefore'),
					text: t(
						status === 'awaiting_approval' ? 'recap.offer.approves' : 'portal.book.requestHint'
					)
				},
				actions: input.justRequested ? [{ kind: 'undo' }] : [],
				bar: bar({ status }, locale, approval)
			};
		}
		case 'withdrawn':
			return { text: plain(t('recap.withdrawn.text')), actions: [], bar: null };
	}
}

/** The card of one item, as this tab knows it now. */
export function storyCard(input: CardInput): StoryCard {
	const { item, translate: t } = input;
	const kind = kindOf(input);
	const offered = kind === 'offer' || kind === 'requested';
	const { text, actions, bar } = told(kind, input);
	return {
		key: item.key,
		kind,
		item,
		title: item.book?.title ?? item.title,
		cover: item.book?.cover_url ?? null,
		caption: offered ? t('recap.state.newForYou') : t(CAPTION[kind]),
		word: offered ? offerWord(item, t) : t(CAPTION[kind]),
		dot: DOT[kind],
		text,
		actions,
		bar,
		asks: kind === 'question' || kind === 'offer',
		question: kind === 'question' || kind === 'answered' ? input.question : null,
		requested: kind === 'requested' ? input.requested : null
	};
}

/** What the clock needs of a card; null is the summary. */
export function cardTiming(card: StoryCard | null): CardTiming {
	return card === null ? { summary: true, asks: false } : { summary: false, asks: card.asks };
}

/** The server's order of the kinds. */
const ORDER: readonly RecapKind[] = ['ready', 'question', 'progress', 'not_found', 'offer'];

/** What this tab knows for `mergeItems`. */
export interface Keeping {
	/** Requests withdrawn in this tab (`withdrawnHere`). */
	withdrawn: ReadonlySet<number>;
	/** The own open request for the book of an offer, made or known in this tab, else null. */
	requestOf: (item: RecapItem) => WishRef | null;
}

/**
 * The request an earlier item stands for because the person acted on it in this tab: a question
 * answered here (the server sends only open ones), an offer whose book was requested here (the
 * server no longer offers it). Null for anything else.
 */
function actedOn(item: RecapItem, keeping: Keeping): number | null {
	if (item.kind === 'question') return item.question?.answer && item.wish ? item.wish.id : null;
	if (item.kind === 'offer') return keeping.requestOf(item)?.id ?? null;
	return null;
}

/**
 * After a reload of the same recap: the new items in the server's order, plus earlier items the
 * server no longer sends because of what the person did in this tab, so that their circle says
 * it ("Zurückgezogen", "Beantwortet", "Neu für dich" with "Schon angefragt.") instead of
 * vanishing or coming back bright under another key. Each goes after the new items of its kind,
 * before those of a later kind.
 *
 * - A request withdrawn here: the server leaves it out. When it sends the request again (put
 *   back), its item wins.
 * - A question answered or an offer requested here: the server sends the request under another
 *   key now (one item per request, "Noch nicht gefunden", "Wird besorgt"), which is left out,
 *   unless it is news that goes before: the book arrived, or another question waits.
 */
export function mergeItems(
	previous: readonly RecapItem[],
	next: readonly RecapItem[],
	keeping: Keeping
): RecapItem[] {
	const keys = new Set(next.map((item) => item.key));
	let merged = [...next];
	const keep = (item: RecapItem): void => {
		const rank = ORDER.indexOf(item.kind);
		const later = merged.findIndex((other) => ORDER.indexOf(other.kind) > rank);
		merged.splice(later === -1 ? merged.length : later, 0, item);
	};
	for (const item of previous) {
		if (keys.has(item.key)) continue;
		if (isWithdrawn(item, keeping.withdrawn)) {
			if (!merged.some((other) => other.wish?.id === item.wish?.id)) keep(item);
			continue;
		}
		const request = actedOn(item, keeping);
		if (request === null) continue;
		const news = merged.some(
			(other) => other.wish?.id === request && (other.kind === 'ready' || other.kind === 'question')
		);
		if (news) continue;
		merged = merged.filter((other) => other.wish?.id !== request);
		keep(item);
	}
	return merged;
}
