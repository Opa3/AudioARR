import type { WishRef } from '#lib/api/catalog.ts';
import type { Question } from '#lib/api/questions.ts';
import {
	dismissRecapOffer,
	getRecap,
	markRecapSeen,
	type Recap,
	type RecapItem
} from '#lib/api/recap.ts';
import { me } from '#lib/app/me.svelte.ts';
import { knownWishes, withdrawnHere } from '#lib/book/known.svelte.ts';
import { requestBook, undoRequest, type RequestResult } from '#lib/book/requesting.svelte.ts';
import { i18n, t } from '#lib/i18n/index.svelte.ts';
import { answering } from '#lib/mine/answering.svelte.ts';
import { SvelteMap, SvelteSet } from 'svelte/reactivity';
import { isWithdrawn, mergeItems, offerRequest, storyCard, type StoryCard } from './cards.ts';
import { continues, forgetSeen, isSeen, readSeen, seenWithin, writeSeen } from './seen.ts';

/*
 * "Seit deinem letzten Besuch" (prototype-spec §4.3, §10.7): what happened to the own requests
 * since the cursor `recap_seen_at` on the server, for the circles on Entdecken and the story over
 * them. Loaded once per visit of Entdecken and on live news, never while the story is open (it
 * would change the cards under the person's finger): a reload then waits for the close. A load
 * keeps the old data until the new comes, and a failure keeps what was there. What the person did
 * here (withdrawn, answered, requested) keeps its circle while the recap is the same one
 * (`mergeItems`), though the server then sends it otherwise or not at all.
 *
 * Seen: the cards the story showed turn their circles grey when it closes, and stay grey in this
 * browser (`seen.ts`) until the cursor moves. It moves (`markRecapSeen`, once per recap) when the
 * summary shows and every item was seen, or on "Zu meinen Hörbüchern".
 */

class RecapStore {
	/** As last loaded for the login; null before the first load that worked, or without login. */
	current = $state.raw<Recap | null>(null);
	/** When it was loaded (`Date.now()`): "Heute" and "Gestern" count from here. */
	loadedAt = $state(0);
	/** Seen in this browser: key → time of the event. The circles of these are grey. */
	readonly seen = new SvelteMap<string, string>();
	/**
	 * Offers requested from their card while it shows, by item key: "Angefragt." with
	 * "Rückgängig", until that or until the card is left (`settleOffers`).
	 */
	readonly requested = new SvelteMap<string, WishRef>();
	/** Offers declined with "Nein, danke" in this tab, by item key: their circles go. */
	readonly dismissed = new SvelteSet<string>();

	/** The items with a circle: those loaded, without the offers declined here. */
	get items(): RecapItem[] {
		const items = this.current?.items ?? [];
		if (this.dismissed.size === 0) return items;
		return items.filter((item) => !this.dismissed.has(item.key));
	}
}

export const recap = new RecapStore();

/** Whose recap it is. */
let login: string | null = null;
/** Counts the loads, so that only the newest lands. */
let loads = 0;
/** The story is open: loads wait for the close. */
let held = false;
/** A load was asked for while the story was open. */
let owed = false;
/** The cards the open story showed: key → time of the event. Nothing renders from it. */
// eslint-disable-next-line svelte/prefer-svelte-reactivity -- bookkeeping, nothing renders from it
const shown = new Map<string, string>();
/** The recaps (`until`) whose cursor went out or moved. */
// eslint-disable-next-line svelte/prefer-svelte-reactivity -- bookkeeping, nothing renders from it
const marked = new Set<string>();
/** The `since` of the recap whose cursor moved: what was seen of it needs no keeping. */
let movedFrom: string | null = null;

async function load(): Promise<void> {
	const who = login;
	if (who === null) return;
	if (held) {
		owed = true;
		return;
	}
	const ticket = ++loads;
	let found: Recap;
	try {
		found = await getRecap();
	} catch {
		// No circles rather than an error: the recap is a greeting, not a task.
		return;
	}
	if (ticket !== loads || who !== login) return;
	if (held) {
		// The story opened meanwhile: it shows what it opened with, the new data after it.
		owed = true;
		return;
	}
	const previous = recap.current;
	// The same recap: the same start, or one cut at 30 days whose start slides from load to load
	// (`continues`); not once the cursor moved from it here.
	const same =
		previous !== null && previous.since !== movedFrom && continues(previous.since, found);
	const items = mergeItems(same ? previous.items.map(withAnswer) : [], found.items, {
		withdrawn: withdrawnHere,
		requestOf: (item) => offerRequest(item, recap.requested, knownWishes).requested
	});
	const seen = new Map([...(same ? recap.seen : []), ...readSeen(who, found)]);
	recap.seen.clear();
	for (const [key, at] of seenWithin(seen, found.since, items)) recap.seen.set(key, at);
	recap.current = { ...found, items };
	recap.loadedAt = Date.now();
}

/** An item with its question as answered here, if it was. */
function withAnswer(item: RecapItem): RecapItem {
	const answered = item.question ? answering.answered.get(item.question.id) : undefined;
	return answered ? { ...item, question: answered } : item;
}

/**
 * The story answered a question, or took the answer back: its item says so from now on, also
 * once the answers of this tab are gone (another tab, `leaveMine`), until the cursor moves. The
 * server sends only open questions, so its reload would else drop the circle of an answered one.
 */
export function noteQuestion(question: Question): void {
	const current = recap.current;
	if (!current?.items.some((item) => item.question?.id === question.id)) return;
	recap.current = {
		...current,
		items: current.items.map((item) =>
			item.question?.id === question.id ? { ...item, question } : item
		)
	};
}

/**
 * Entdecken shows: load the recap of `name` (null: logged out, nothing). Another login forgets
 * the one before, its seen keys and requested offers.
 */
export function visitRecap(name: string | null): Promise<void> {
	if (name !== login) {
		forgetRecap();
		login = name;
	}
	return load();
}

/** Live news about the own requests: load again; while the story is open once it closed. */
export function reloadRecap(): Promise<void> {
	return load();
}

/** The story opened (true) or closed (false): loads wait while it is open. */
export function holdRecap(open: boolean): void {
	if (held === open) return;
	held = open;
	if (!open && owed) {
		owed = false;
		void load();
	}
}

/** A card of the story came into view (not the summary). */
export function cardShown(item: Pick<RecapItem, 'key' | 'occurred_at'>): void {
	shown.set(item.key, item.occurred_at);
}

/** The story closed: what it showed is seen (grey circles), and kept in this browser. */
export function storyEnded(): void {
	for (const [key, at] of shown) recap.seen.set(key, at);
	shown.clear();
	const current = recap.current;
	if (login === null || current === null || current.since === movedFrom) return;
	writeSeen(login, current.since, recap.seen);
}

/** Every item of the recap was seen, in this showing or before. */
function allSeen(current: Recap): boolean {
	return current.items.every((item) => {
		const at = shown.get(item.key) ?? recap.seen.get(item.key);
		return at === item.occurred_at;
	});
}

/** Move the cursor on the server, once per recap; a failure lets a later try go out again. */
async function moveCursor(): Promise<void> {
	const current = recap.current;
	const who = login;
	if (current === null || who === null || marked.has(current.until)) return;
	marked.add(current.until);
	try {
		await markRecapSeen(current.until);
	} catch {
		marked.delete(current.until);
		return;
	}
	if (who !== login) return;
	movedFrom = current.since;
	forgetSeen(who);
}

/** The summary showed: when every item was seen, the cursor moves. */
export function summaryReached(): Promise<void> {
	const current = recap.current;
	if (current === null || !allSeen(current)) return Promise.resolve();
	return moveCursor();
}

/** "Zu meinen Hörbüchern": the cursor moves. */
export function leftToMine(): Promise<void> {
	return moveCursor();
}

/**
 * The card of `item` as this tab knows it now (reactive): an answer given here, a request made
 * from an offer or known for its book, a request withdrawn here. The circles and the story read
 * it alike. `now`: "Seit heute" counts from here.
 */
export function cardFor(item: RecapItem, now: number): StoryCard {
	const question = item.question
		? (answering.answered.get(item.question.id) ?? item.question)
		: null;
	return storyCard({
		item,
		question,
		...offerRequest(item, recap.requested, knownWishes),
		withdrawn: isWithdrawn(item, withdrawnHere),
		approval: me.current?.requires_approval ?? true,
		now,
		locale: i18n.locale,
		translate: t
	});
}

/**
 * "Anfragen" on the card of an offer: the offered book, undoably, without the toast (the card
 * says "Angefragt." and offers "Rückgängig" itself, prototype-spec §10.3). Through the requesting
 * of the book (`requestBook`), so that the covers, the badge and the room left follow. `shown`:
 * the card still shows, and says a failure under its buttons; else a toast says it. Null for an
 * offer without a book to ask for.
 */
export function requestOffer(
	item: RecapItem,
	options: { shown: () => boolean }
): Promise<RequestResult> | null {
	const asin = item.book?.asin ?? null;
	if (item.kind !== 'offer' || asin === null) return null;
	return requestBook({
		asin,
		editions: [asin],
		title: item.book?.title ?? item.title,
		wish: { edition_asin: asin, undoable: true },
		shown: options.shown,
		quiet: true,
		onwish: (wish) =>
			recap.requested.set(item.key, { id: wish.id, status: wish.status, mine: true })
	});
}

/**
 * "Rückgängig" on the card of an offer just requested: as if it had never been asked, and the
 * card asks again. False when it did not go through (too late: a toast says why).
 */
export async function undoOffer(item: RecapItem): Promise<boolean> {
	const made = recap.requested.get(item.key);
	const asin = item.book?.asin ?? null;
	if (!made || asin === null) return false;
	const done = await undoRequest({
		asin,
		editions: [asin],
		id: made.id,
		title: item.book?.title ?? item.title
	});
	if (done) recap.requested.delete(item.key);
	return done;
}

/**
 * The card of an offer requested in this showing was left, or the story closed: it no longer
 * offers "Rückgängig" and reads "Schon angefragt." when it shows again (prototype-spec §10.3).
 */
export function settleOffers(): void {
	recap.requested.clear();
}

/**
 * "Nein, danke" to an offer: the server keeps it, and neither the recap nor the suggestions
 * offer the book again. Its circle and its row in the summary go at once. A failure is not
 * said: the offer simply comes back.
 */
export async function dismissOffer(item: RecapItem): Promise<void> {
	const id = item.book?.id ?? null;
	if (item.kind !== 'offer' || id === null) return;
	recap.dismissed.add(item.key);
	try {
		await dismissRecapOffer(id);
	} catch {
		recap.dismissed.delete(item.key);
	}
}

/** The circle of `item` is grey. */
export function circleSeen(item: Pick<RecapItem, 'key' | 'occurred_at'>): boolean {
	return isSeen(recap.seen, item);
}

/** Logout, another login, and tests: forget everything. */
export function forgetRecap(): void {
	loads++;
	login = null;
	owed = false;
	movedFrom = null;
	shown.clear();
	marked.clear();
	recap.current = null;
	recap.loadedAt = 0;
	recap.seen.clear();
	recap.requested.clear();
	recap.dismissed.clear();
}
