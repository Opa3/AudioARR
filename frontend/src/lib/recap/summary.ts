import type { Locale, MessageKey, Params } from '#lib/i18n/translate.ts';
import { portalState, stateWord } from '#lib/portal/state.ts';
import type { CardKind, StoryCard } from './cards.ts';

/*
 * The rows of the last card, "Das war alles seit Freitag." (prototype-spec §10.4): one per group
 * of cards, with a line, a line under it and up to three mini covers. Several cards of a group
 * are counted in words ("Zwei Hörbücher bereit zum Hören"), the new volumes go by author.
 */

type Translate = (key: MessageKey, params?: Params) => string;

export type RowKind =
	'ready' | 'questions' | 'answered' | 'progress' | 'not_found' | 'withdrawn' | 'offer';

export interface SummaryRow {
	kind: RowKind;
	line: string;
	sub: string;
	/** Up to three cover addresses (null: no picture). */
	covers: (string | null)[];
	/** The keys of the cards in the row. */
	keys: string[];
}

/** The covers a row shows at most. */
const COVERS = 3;

/** The number words go up to twelve, then digits. */
const WORDS = 12;

/** "Keine", "Eine", … "Zwölf", then digits; in English "No" … "Twelve". */
export function numberWord(count: number, translate: Translate): string {
	return Number.isInteger(count) && count >= 0 && count <= WORDS
		? translate(`recap.number.${count}` as MessageKey)
		: String(count);
}

/** The first letter small, for a state word after "·": "wartet auf Freigabe". */
function lowerFirst(text: string, locale: Locale): string {
	return text.charAt(0).toLocaleLowerCase(locale) + text.slice(1);
}

function row(kind: RowKind, cards: readonly StoryCard[], line: string, sub: string): SummaryRow {
	return {
		kind,
		line,
		sub,
		covers: cards.slice(0, COVERS).map((card) => card.cover),
		keys: cards.map((card) => card.key)
	};
}

function titles(cards: readonly StoryCard[]): string {
	return cards.map((card) => card.title).join(', ');
}

/** Where an offer stands: its request's state word, or "noch nicht angefragt". */
function offerState(card: StoryCard, options: { locale: Locale; translate: Translate }): string {
	const standing = card.requested
		? portalState({ status: card.requested.status }, options.locale)
		: null;
	return standing
		? lowerFirst(stateWord(standing, options.translate), options.locale)
		: options.translate('recap.summary.notRequested');
}

/** The rows for the cards of the story, in the order of the groups. */
export function summaryRows(
	cards: readonly StoryCard[],
	options: { locale: Locale; translate: Translate }
): SummaryRow[] {
	const t = options.translate;
	const of = (...kinds: CardKind[]) => cards.filter((card) => kinds.includes(card.kind));
	const count = (found: readonly StoryCard[]) => numberWord(found.length, t);
	const rows: SummaryRow[] = [];

	const ready = of('ready');
	if (ready.length > 0) {
		const line =
			ready.length === 1
				? t('portal.state.ready')
				: t('recap.summary.readyMany', { count: count(ready) });
		rows.push(row('ready', ready, line, titles(ready)));
	}

	// Open questions first; once all are answered, that they were.
	const open = of('question');
	const answered = of('answered');
	if (open.length > 0) {
		const line =
			open.length === 1
				? t('recap.summary.question')
				: t('recap.summary.questions', { count: count(open) });
		rows.push(row('questions', open, line, t('recap.summary.questionsWhere')));
	} else if (answered.length > 0) {
		const line =
			answered.length === 1
				? t('recap.summary.answered')
				: t('recap.summary.answeredMany', { count: count(answered) });
		rows.push(row('answered', answered, line, t('recap.summary.answeredThanks')));
	}

	const moving = of('progress');
	if (moving.length > 0) {
		const line =
			moving.length === 1
				? t('portal.state.onTheWay')
				: t('recap.summary.progressMany', { count: count(moving) });
		rows.push(row('progress', moving, line, titles(moving)));
	}

	const lost = of('not_found');
	if (lost.length > 0) {
		const line =
			lost.length === 1
				? t('portal.state.notFound')
				: t('recap.summary.notFoundMany', { count: count(lost) });
		rows.push(
			row('not_found', lost, line, t('recap.summary.notFoundSub', { titles: titles(lost) }))
		);
	}

	const withdrawn = of('withdrawn');
	if (withdrawn.length > 0) {
		const line =
			withdrawn.length === 1
				? t('recap.state.withdrawn')
				: t('recap.summary.withdrawnMany', { count: count(withdrawn) });
		rows.push(row('withdrawn', withdrawn, line, titles(withdrawn)));
	}

	// One row per author: "Neu von Marc-Uwe Kling".
	const authors = new Map<string, StoryCard[]>();
	for (const card of of('offer', 'requested')) {
		const group = authors.get(card.word);
		if (group) group.push(card);
		else authors.set(card.word, [card]);
	}
	for (const [word, group] of authors) {
		const sub = group
			.map((card) =>
				t('recap.summary.offerSub', { title: card.title, state: offerState(card, options) })
			)
			.join(', ');
		rows.push(row('offer', group, word, sub));
	}

	return rows;
}
