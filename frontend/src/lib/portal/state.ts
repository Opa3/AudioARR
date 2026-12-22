/**
 * Where a book or a request stands, in the words of the request app (docs/oberflaeche.md
 * #request-app-nutzer). One helper for every place of the portal, so that a state always reads
 * the same: a fixed word with a dot in a fixed colour, never the colour alone (WCAG 1.4.1).
 *
 * The admin area keeps its own words and tones (`lib/wishes/labels.ts`, `progress.ts`); the
 * backend decides, this only words it for people without computer knowledge. The portal shows no
 * red: what needs an admin "Wird besorgt" with a sentence saying an admin looks at it.
 */
import type { WishRef, WishStatus } from '#lib/api/catalog.ts';
import type { RequestProgress, VolumeCounts, Wish } from '#lib/api/wishes.ts';
import { formatDate, isUndated } from '#lib/format.ts';
import type { MessageKey, Params } from '#lib/i18n/translate.ts';

type Translate = (key: MessageKey, params?: Params) => string;

/**
 * The states a person sees. The first five are the fixed words of the portal; `release` waits
 * for the release day, `not_possible` and `cancelled` end a request.
 */
export type PortalState =
	| 'waiting'
	| 'on_the_way'
	| 'not_found'
	| 'ready'
	| 'question'
	| 'release'
	| 'not_possible'
	| 'cancelled';

/**
 * The colour of the dot: green is ready, blue waits or is on its way, amber needs the person.
 * `paper`, the colour of the text, is for words that are no state of a request ("Neu von …",
 * "Zurückgezogen" in "Seit deinem letzten Besuch").
 */
export type Dot = 'ok' | 'info' | 'warn' | 'faint' | 'paper';

export const dotClass: Record<Dot, string> = {
	ok: 'bg-ok',
	info: 'bg-info',
	warn: 'bg-warn',
	faint: 'bg-fg-faint',
	paper: 'bg-fg'
};

export interface Standing {
	state: PortalState;
	/** The word, with `{date}` for `release`. */
	word: MessageKey;
	params: Params;
	dot: Dot;
	/** The sentence that says what happens next, if there is one. */
	hint: MessageKey | null;
	/** Of the four steps, the one it is at (0 to 3), or null once it ended. */
	step: number | null;
}

/**
 * What a place knows about a book or a request; hits and wishes both fit. Every place passes
 * what it has, so that one request reads the same wherever it shows.
 */
export interface StateInput {
	/** The book is in the library. */
	owned?: boolean;
	/** The open request for the book, or the request itself. */
	status?: WishStatus | null;
	progress?: RequestProgress | null;
	/**
	 * The release day of the book (YYYY-MM-DD). Where no progress comes along (search hits), an
	 * open request for a book that is not out yet waits for its day, as the progress would say.
	 */
	releaseDate?: string | null;
	/**
	 * A question waits for the person's answer (`wishAsks`: `WishRef.asks_you` of a hit, the open
	 * `WishOut.question` of a request or one of its volumes). "Frage an dich" never shows before
	 * the data says so.
	 */
	asksYou?: boolean;
	/**
	 * In the library, but the person's own account in Audiobookshelf does not show it: each
	 * person sees only their books there, and this one is not unlocked for them yet (`locked`
	 * of a hit, `isLocked` in `lib/book/unlocking.svelte.ts`). The word says "In der
	 * Bibliothek" then, not "Bereit zum Hören", which would promise it in the app.
	 */
	locked?: boolean;
}

const WORD: Record<PortalState, MessageKey> = {
	waiting: 'portal.state.waiting',
	on_the_way: 'portal.state.onTheWay',
	not_found: 'portal.state.notFound',
	ready: 'portal.state.ready',
	question: 'portal.state.question',
	release: 'portal.state.release',
	not_possible: 'portal.state.notPossible',
	cancelled: 'portal.state.cancelled'
};

const DOT: Record<PortalState, Dot> = {
	waiting: 'info',
	on_the_way: 'info',
	not_found: 'info',
	ready: 'ok',
	question: 'warn',
	release: 'info',
	not_possible: 'faint',
	cancelled: 'faint'
};

function make(
	state: PortalState,
	hint: MessageKey | null,
	step: number | null,
	params: Params = {}
): Standing {
	return { state, word: WORD[state], params, dot: DOT[state], hint, step };
}

const ON_THE_WAY: MessageKey = 'portal.hint.onTheWay';
const ADMIN: MessageKey = 'portal.hint.adminChecking';

/** Statuses in which the backend's progress waits for the release day of a book not out yet. */
const SEARCH_STATUSES: ReadonlySet<WishStatus> = new Set(['pending', 'searching', 'not_found']);

/** Waiting for the release day; an announced book without one says just that. */
function release(day: string, locale: string): Standing {
	if (!isUndated(day)) return make('release', ON_THE_WAY, 2, { date: formatDate(day, locale) });
	return { ...make('release', ON_THE_WAY, 2), word: 'portal.state.releaseOpen' };
}

/** Today in UTC, YYYY-MM-DD, as the backend and the covers compare release days. */
function today(): string {
	return new Date().toISOString().slice(0, 10);
}

/** By the status alone, where no progress came with it (a hit just asked for, a volume). */
function byStatus(status: WishStatus, releaseDate: string | null, locale: string): Standing | null {
	if (SEARCH_STATUSES.has(status) && releaseDate !== null && releaseDate > today()) {
		return release(releaseDate, locale);
	}
	switch (status) {
		case 'awaiting_approval':
			return make('waiting', ON_THE_WAY, 1);
		case 'pending':
		case 'searching':
		case 'downloading':
		case 'importing':
		case 'converting':
			return make('on_the_way', ON_THE_WAY, 2);
		case 'not_found':
			return make('not_found', 'portal.hint.notFound', 2);
		case 'needs_attention':
		case 'failed':
			return make('on_the_way', ADMIN, 2);
		case 'fulfilled':
			return make('ready', 'portal.hint.ready', 3);
		case 'rejected':
			return make('not_possible', null, null);
		case 'cancelled':
			return make('cancelled', null, null);
	}
}

/** By the progress the backend reports: its stage and its hint go before the status. */
function byProgress(
	progress: RequestProgress,
	status: WishStatus | null,
	locale: string
): Standing | null {
	switch (progress.stage) {
		case 'available':
			return make('ready', 'portal.hint.ready', 3);
		case 'rejected':
			return make('not_possible', null, null);
		case 'cancelled':
			return make('cancelled', null, null);
		case 'awaiting_approval':
			return make('waiting', ON_THE_WAY, 1);
	}
	switch (progress.hint) {
		case 'waiting_for_release':
			return progress.release_date
				? release(progress.release_date, locale)
				: make('on_the_way', ON_THE_WAY, 2);
		case 'not_found':
			return make('not_found', 'portal.hint.notFound', 2);
		case 'stalled':
			return make('on_the_way', 'portal.hint.slow', 2);
		case 'queued':
			return make('on_the_way', 'portal.hint.queued', 2);
		case 'paused':
			return make('on_the_way', 'portal.hint.paused', 2);
		case 'waiting_turn':
			return make('on_the_way', 'portal.hint.waitingTurn', 2);
		case 'admin_checking':
		case 'failed':
			return make('on_the_way', ADMIN, 2);
		default:
			// A series whose open volumes all found nothing: its progress counts them as searching
			// without a hint, its status says not found, and so does every place that has only that.
			return status === 'not_found'
				? make('not_found', 'portal.hint.notFound', 2)
				: make('on_the_way', ON_THE_WAY, 2);
	}
}

/**
 * Where it stands for the person who looks, or null: not asked for and not in the library, so
 * it can be asked for.
 */
export function portalState(input: StateInput, locale: string): Standing | null {
	const status = input.status ?? null;
	const progress = input.progress ?? null;
	// In the library, or the request arrived there: ready to listen, also while its files are
	// still being merged into one M4B (stage `converting` after `fulfilled`). The book can be
	// played then, the personal message "available" went out with the import, and the book page
	// knows only that the book is in the library. Locked, it is only in the library: the own
	// account in Audiobookshelf shows it once unlocked.
	if (input.owned || status === 'fulfilled') {
		return input.locked
			? { ...make('ready', null, 3), word: 'portal.state.locked' }
			: make('ready', 'portal.hint.ready', 3);
	}
	if (!status && !progress) return null;
	const found = progress
		? byProgress(progress, status, locale)
		: status
			? byStatus(status, input.releaseDate ?? null, locale)
			: null;
	// A question lies over an open request; it keeps the step the request is at. "Geht gerade
	// nicht" asks too (it offers to keep the book in mind), over a request that ended: no step.
	if (input.asksYou && found && found.state !== 'ready' && found.state !== 'cancelled') {
		return make('question', null, found.step);
	}
	return found;
}

/**
 * A question waits for the person: `asks_you` of a hit (about the book, its series or a
 * volume), or the open question of a request or of one of its volumes.
 */
export function wishAsks(
	ref: WishRef | Pick<Wish, 'question' | 'volumes'> | null | undefined
): boolean {
	if (!ref) return false;
	if ('asks_you' in ref && ref.asks_you) return true;
	if (!('volumes' in ref)) return false;
	return (
		ref.question?.state === 'open' ||
		ref.volumes.some((volume) => volume.question?.state === 'open')
	);
}

/** The word for display, `{date}` filled in. */
export function stateWord(standing: Standing, t: Translate): string {
	return t(standing.word, standing.params);
}

/** The four steps of every request, in the person's words. */
export const STEPS: readonly MessageKey[] = [
	'portal.step.ask',
	'portal.step.approve',
	'portal.step.fetch',
	'portal.step.listen'
];

export type StepState = 'done' | 'now' | 'todo';

/** The steps with what is done, where it is now and what is still to come. None once ended. */
export function portalSteps(standing: Standing | null): { key: MessageKey; state: StepState }[] {
	const at = standing?.step ?? null;
	if (at === null) return [];
	return STEPS.map((key, index) => ({
		key,
		state: index < at ? 'done' : index === at ? 'now' : 'todo'
	}));
}

/**
 * The sentence under the word on the page of a request. "Wir melden uns" is moot once there is
 * something to hear (`listen`, a series with volumes ready) and not true once the person switched
 * off the messages about this request (`notify` false): then it says that none will come.
 */
export function requestHint(
	standing: Standing | null,
	{ listen = false, notify = null }: { listen?: boolean; notify?: boolean | null } = {}
): MessageKey | null {
	const hint = standing?.hint ?? null;
	if (!standing || hint === null || standing.state === 'ready') return null;
	if (hint !== ON_THE_WAY) return hint;
	if (listen) return null;
	return notify === false ? 'portal.hint.noMessage' : hint;
}

/** "3 von 12 Bänden bereit zum Hören, 2 werden besorgt": the volumes of a series request. */
export function volumeWords(volumes: VolumeCounts, t: Translate): string {
	const parts = [t('portal.volumes.ready', { available: volumes.available, total: volumes.total })];
	const way =
		volumes.searching +
		volumes.downloading +
		volumes.importing +
		volumes.converting +
		volumes.problems;
	if (way === 1) parts.push(t('portal.volumes.onTheWayOne'));
	else if (way > 1) parts.push(t('portal.volumes.onTheWay', { count: way }));
	if (volumes.awaiting_approval === 1) parts.push(t('portal.volumes.waitingOne'));
	else if (volumes.awaiting_approval > 1)
		parts.push(t('portal.volumes.waiting', { count: volumes.awaiting_approval }));
	return parts.join(', ');
}
