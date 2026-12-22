<script lang="ts">
	import { page } from '$app/state';
	import { can } from '#lib/api/auth.ts';
	import type { CatalogHit } from '#lib/api/catalog.ts';
	import { getBookPage, type BookPage } from '#lib/api/discover.ts';
	import { problemOf, type Problem } from '#lib/api/problems.ts';
	import { listQuestions, type Question, type QuestionAnswer } from '#lib/api/questions.ts';
	import { getWish, openStatuses, type Wish } from '#lib/api/wishes.ts';
	import { me } from '#lib/app/me.svelte.ts';
	import { concerns, mayWithdraw } from '#lib/app/requests.ts';
	import { isUpcoming } from '#lib/discover/facts.ts';
	import { authorHref, narratorHref, seriesHref } from '#lib/discover/links.ts';
	import SampleButton from '#lib/discover/SampleButton.svelte';
	import { coverTint } from '#lib/discover/tint.ts';
	import { formatDate, isUndated } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { reloadOnLive } from '#lib/live.ts';
	import {
		answer,
		answering,
		ensureQuestions,
		questionFor,
		reopen
	} from '#lib/mine/answering.svelte.ts';
	import { thankYou } from '#lib/mine/thanks.ts';
	import { reducedMotion, transitionOf } from '#lib/motion.ts';
	import { portalState, wishAsks } from '#lib/portal/state.ts';
	import { laterWords, questionPart, questionText } from '#lib/questions/words.ts';
	import StateWord from '#lib/portal/StateWord.svelte';
	import { announce } from '#lib/portal/toast.svelte.ts';
	import { accountSettled } from '#lib/account/account.svelte.ts';
	import { claimTip } from '#lib/tour/tips.svelte.ts';
	import { busyStatuses } from '#lib/wishes/labels.ts';
	import { toggleSave, watching } from '#lib/watchlist/watching.svelte.ts';
	import { ArrowLeft, BookAudio, Bookmark, ExternalLink } from '@lucide/svelte';
	import { onDestroy, tick, untrack } from 'svelte';
	import type { Attachment } from 'svelte/attachments';
	import type { TransitionConfig } from 'svelte/transition';
	import {
		bookActions,
		openStanding,
		sentenceText,
		type CtaKind,
		type Sentence
	} from './actions.ts';
	import BookMore from './BookMore.svelte';
	import { factPills } from './facts.ts';
	import {
		armTabFlight,
		cameByNavigation,
		disarmTabFlight,
		flyIntoBook,
		takeDeparture,
		type Flight
	} from './fly.ts';
	import { bookRequest, foldStart, type Fold, type FoldBook } from './fold.ts';
	import Journey from './Journey.svelte';
	import { journey } from './journey.ts';
	import { knownMark, rememberLoaded, wishOf } from './known.svelte.ts';
	import {
		ANSWER_MAX_LENGTH,
		answerBefore,
		askedWish,
		asBookQuestion,
		asksAbout,
		asksForAnswers,
		bookQuestion,
		newestAnswer,
		offerFacts
	} from './question.ts';
	import RequestFold from './RequestFold.svelte';
	import {
		outcomeSentence,
		requestBook,
		requesting,
		seriesRequested,
		withdrawRequest,
		type RequestOutcome
	} from './requesting.svelte.ts';
	import { SHIELD_MS } from './shield.ts';
	import { isLocked, unlock, unlocked, unlocking, unlockProblem } from './unlocking.svelte.ts';

	/**
	 * One book of the request app (portal prototype "Buch als Bühne", docs/oberflaeche.md): a
	 * stage in the colour of its cover with the big cover, the title, the names and the facts,
	 * one light button and what goes with it; below it the fold "Sprache und Fassung wählen" and
	 * the four steps. `sheet`: inside `BookSheet`, on phones. `page`: the route of the book, on
	 * every width (from 900px beside the side bar, on phones after a link from outside).
	 *
	 * The book follows its request: what this tab learnt last (`knownWishes`, after "Anfragen",
	 * "Rückgängig", withdrawing, restoring), the live events and, while AudioARR works on it, a
	 * look every 10 seconds at the own request (never at Audible). A book of the library that the
	 * own account in Audiobookshelf does not show offers "Freischalten" instead of "Jetzt hören";
	 * what this tab unlocked holds over data that still says `locked` (`unlocking.svelte.ts`).
	 *
	 * A question to the person about their request (prototype-spec §7.3, §7.5) stands above the
	 * answers: why it asks and the question, the yes on the light button, the no as a ghost under
	 * it. The answers go through the answering store of "Meine Hörbücher", so that a card and a
	 * book never disagree; afterwards "Danke!" and the thanks stand in place of the hint, with
	 * "Antwort ändern" while the answer can still change.
	 */
	let {
		asin,
		shell,
		onclose,
		titleId: givenTitleId
	}: {
		asin: string;
		shell: 'sheet' | 'page';
		/** The X, "Schließen" and "Zurück". */
		onclose: () => void;
		/** The id of the title, for `aria-labelledby` of the sheet. */
		titleId?: string;
	} = $props();

	const ownId = $props.id();
	const titleId = $derived(givenTitleId ?? `${ownId}-title`);
	const sheet = $derived(shell === 'sheet');
	const wide = $derived(shell === 'page');
	const mayRequest = $derived(can(page.data.auth?.user, 'request'));

	let data = $state<BookPage | null>(null);
	/** Why the book could not be loaded. */
	let loadProblem = $state<'offline' | 'failed' | null>(null);
	/** The person's own request for the book, as `GET /wishes/{id}` gives it. */
	let ownWish = $state<Wish | null>(null);
	/** A request of the book that turned out to be someone else's. */
	let foreign = $state<number | null>(null);
	let fold = $state<Fold>({ language: 'only', version: 'any', note: '' });
	let foldOpen = $state(false);
	/** What went wrong the last time, said under the button instead of the hint. */
	let failure = $state<RequestOutcome | Sentence | null>(null);
	let saving = $state(false);
	let withdrawing = $state(false);
	let coverFailed = $state(false);
	let tint = $state<string | null>(null);
	let root = $state<HTMLElement | null>(null);
	let title = $state<HTMLElement | null>(null);
	let cta = $state<HTMLElement | null>(null);
	/**
	 * `answering.changes` when the own request was last asked for: an answer or an undo in this
	 * tab since then is newer than what it says about its question.
	 */
	let ownAt = $state(-1);
	/** "Antworten" to an admin's own question opened the field for the person's words. */
	let writing = $state(false);
	let words = $state('');
	let field = $state<HTMLTextAreaElement | null>(null);
	/** "Ja, jetzt hören" answered here: the request took the book of the library, with its link. */
	let taken = $state<Wish | null>(null);
	/**
	 * The newest answer about the own request this book learnt, from the request itself or by
	 * asking (`lookForAnswers`), for the sentence after a "no" (`answerBefore`).
	 */
	let lastAnswer = $state.raw<Question | null>(null);
	/** The answers were asked for in this opening of the book: once more only after a live update. */
	let answersAsked = false;

	/**
	 * "Anfragen" here made the request: the rail of the steps grows (`Journey`), and closing the
	 * book sends its cover to "Meine Hörbücher" (`armTabFlight`).
	 */
	let grow = $state(0);

	/**
	 * "Angefragt" came by a tap here ("Anfragen", or "Rückgängig" after withdrawing): its check
	 * draws itself (`draw-check`). A book asked for before, loaded again or changed by a live event
	 * shows the check standing: nothing moves without a tap.
	 */
	let drawCheck = $state(false);

	/**
	 * The cover of the tap that opened the book flies onto the big cover (`lib/book/fly.ts`),
	 * which stays invisible until it landed: `slot` is the big cover, or its sketch while the book
	 * loads. Another book, the book closing or the page leaving cancel the flight.
	 */
	let landing = $state(false);
	let flight: Flight | null = null;
	let slot: HTMLElement | null = null;
	let flightFor = 0;

	function startFlight(wanted: string): void {
		flight?.cancel();
		flight = null;
		const token = ++flightFor;
		const from = takeDeparture(wanted);
		landing = from !== null && !reducedMotion();
		if (!from || !landing) return;
		// At the next frame the router has put the page at its top and the sheet is at its own.
		requestAnimationFrame(() => {
			if (token !== flightFor) return;
			const started = alive && slot?.isConnected ? flyIntoBook(from, slot) : null;
			if (!started) {
				landing = false;
				return;
			}
			flight = started;
			void started.done.then(() => {
				if (flight !== started) return;
				flight = null;
				landing = false;
			});
		});
	}

	/** The cover's place in the book: where the flight lands, followed when it moves. */
	const coverSlot: Attachment<HTMLElement> = (node) => {
		slot = node;
		flight?.retarget(node);
		return () => {
			if (slot === node) slot = null;
		};
	};

	let alive = true;
	onDestroy(() => {
		alive = false;
		flightFor += 1;
		flight?.cancel();
		flight = null;
		// The close took its flight already; a request answered while the sheet slid out (or the
		// page left) must not send the cover the next time this book closes.
		if (shownBefore !== null) disarmTabFlight(shownBefore);
	});

	/** Every edition of the book: a request is for the book, so they all show it. */
	function editionsOf(found: BookPage): string[] {
		return [...new Set([found.book.asin, ...found.editions.map((edition) => edition.asin)])];
	}

	/** The own request with this id; `foreign` when it is someone else's. */
	async function ownRequest(id: number): Promise<Wish | 'foreign' | null> {
		try {
			return await getWish(id);
		} catch (cause) {
			const status = problemOf(cause).status;
			return status === 403 || status === 404 ? 'foreign' : null;
		}
	}

	/**
	 * The own request searches on and does not bring its newest answer along (its window to change
	 * the answer closed): ask for its answered questions, for the sentence after a "no". Never for
	 * someone else's request; a failure leaves the hint as the status says it.
	 */
	async function lookForAnswers(wish: Wish): Promise<void> {
		if (!asksForAnswers(wish)) return;
		const wanted = asin;
		answersAsked = true;
		try {
			const found = await listQuestions({ wish_id: wish.id, state: 'answered', mine: true });
			const newest = newestAnswer(found, wish.id);
			if (!alive || wanted !== asin || newest === null) return;
			if (lastAnswer === null || lastAnswer.wish_id !== wish.id || newest.id >= lastAnswer.id) {
				lastAnswer = newest;
			}
		} catch {
			// Without it the hint says what the status says.
		}
	}

	/** `live`: a live event about the request brought it, and it may have changed its answer. */
	async function load(wanted: string, live = false): Promise<void> {
		const mark = knownMark();
		const at = untrack(() => answering.changes);
		let found: BookPage;
		let own: Wish | 'foreign' | null = null;
		try {
			found = await getBookPage(wanted);
			const ref = found.book.wish;
			if (ref && ref.mine !== false) own = await ownRequest(ref.id);
		} catch (cause) {
			if (alive && wanted === asin && data === null) {
				loadProblem = problemOf(cause).status === null ? 'offline' : 'failed';
			}
			return;
		}
		if (!alive || wanted !== asin) return;
		const ref = found.book.wish;
		data = found;
		loadProblem = null;
		ownWish = own === 'foreign' ? null : own;
		ownAt = at;
		foreign = own === 'foreign' && ref ? ref.id : null;
		const loaded = ownWish !== null && ref !== null && ownWish.id === ref.id ? ownWish : null;
		if (loaded && (live || !answersAsked)) void lookForAnswers(loaded);
		rememberLoaded(
			editionsOf(found),
			ref && {
				id: ref.id,
				status: loaded ? loaded.status : ref.status,
				mine: own === 'foreign' ? false : own ? true : ref.mine,
				// The covers say "Frage an dich" from it, also those under the sheet.
				asks_you: loaded ? asksAbout(loaded, ref) : ref.asks_you
			},
			mark
		);
	}

	/**
	 * Look at the own request again; the whole book once it ended (there, or free to ask). `live`:
	 * a live event about it brought it, so its answers are asked for again where needed.
	 */
	async function refreshOwn(id: number, live = false): Promise<void> {
		const wanted = asin;
		const mark = knownMark();
		const at = untrack(() => answering.changes);
		const before = untrack(() => wishRef);
		const found = await ownRequest(id);
		if (!alive || wanted !== asin || data === null) return;
		// Gone (undone while the event was on its way: ids come back after a delete) or not ours
		// after all: the book says which.
		if (found === 'foreign') {
			void load(wanted, live);
			return;
		}
		if (found === null) return;
		if (!openStatuses.includes(found.status)) {
			void load(wanted, live);
			return;
		}
		ownWish = found;
		ownAt = at;
		if (live) void lookForAnswers(found);
		rememberLoaded(
			editionsOf(data),
			{ id: found.id, status: found.status, mine: true, asks_you: asksAbout(found, before) },
			mark
		);
	}

	// Another book: start afresh, with the fold closed and preselected again. The book before it
	// sends no cover to "Meine Hörbücher" any more: it is not the one that closes.
	let foldFor: string | null = null;
	let focusedFor: string | null = null;
	let shownBefore: string | null = null;
	$effect(() => {
		const wanted = asin;
		untrack(() => {
			if (shownBefore !== null && shownBefore !== wanted) disarmTabFlight(shownBefore);
			shownBefore = wanted;
			data = null;
			loadProblem = null;
			ownWish = null;
			foreign = null;
			failure = null;
			coverFailed = false;
			ownAt = -1;
			writing = false;
			words = '';
			taken = null;
			lastAnswer = null;
			answersAsked = false;
			drawCheck = false;
			startFlight(wanted);
		});
		void load(wanted);
	});

	const book = $derived(data?.book ?? null);
	const editions = $derived(data ? editionsOf(data) : []);
	const foldBook = $derived<FoldBook>({
		language: book?.language ?? null,
		fallback: data?.fallback_language ?? null
	});

	$effect(() => {
		if (!data || foldFor === asin) return;
		foldFor = asin;
		const start = foldStart(foldBook);
		untrack(() => {
			fold = start;
			foldOpen = false;
		});
	});

	// The title takes the focus once it is there, unless the person moved it elsewhere already.
	$effect(() => {
		if (!title || !root || focusedFor === asin) return;
		focusedFor = asin;
		const active = document.activeElement;
		if (!active || active === document.body || active.contains(root)) {
			title.focus({ preventScroll: true });
		}
	});

	$effect(() => {
		const url = book?.cover_url;
		let current = true;
		tint = null;
		void coverTint(url).then((found) => {
			if (current) tint = found;
		});
		return () => {
			current = false;
		};
	});

	/** The open request as this tab knows it: what it learnt last, else what the book says. */
	const wishRef = $derived(book ? wishOf({ asin, wish: book.wish }) : null);
	/** The own request loaded for it. */
	const own = $derived(
		ownWish !== null && wishRef !== null && ownWish.id === wishRef.id ? ownWish : null
	);
	const mine = $derived(wishRef !== null && wishRef.mine !== false && foreign !== wishRef.id);

	/**
	 * The own question about the book, open or answered while its answer can change: that of the
	 * own request, or what the answering store knows (newer after an answer or an undo here, and
	 * the only place that knows "Geht gerade nicht", whose request is not on the book any more).
	 */
	const question = $derived.by(() => {
		if (!book || !mayRequest) return null;
		const stored = questionFor({
			asins: editions,
			bookId: book.book_id,
			wishId: wishRef?.id ?? null
		});
		return bookQuestion({ own, stored, ownFresh: ownAt === answering.changes });
	});
	/**
	 * "Ja, jetzt hören" answered here: the request now has the book of the library (it may be
	 * another one than this), and "Jetzt hören" opens that.
	 */
	const takenNow = $derived(
		taken !== null &&
			question?.reason === 'in_library' &&
			question.state === 'answered' &&
			question.answer === 'yes' &&
			question.wish_id === taken.id
			? taken
			: null
	);
	// The request brings its newest answer along while a search runs: keep it, so that the
	// sentence after a "no" stays when the next look at the request no longer has it.
	$effect(() => {
		const carried = own?.question;
		if (carried?.state !== 'answered') return;
		untrack(() => {
			if (
				lastAnswer === null ||
				lastAnswer.wish_id !== carried.wish_id ||
				carried.id >= lastAnswer.id
			) {
				lastAnswer = carried;
			}
		});
	});
	/**
	 * After a "no" that kept the own request searching, what is still missing ("Die ungekürzte
	 * Fassung gibt es noch nicht."), for the hint under "Angefragt"; the thanks go first.
	 */
	const later = $derived.by(() => {
		const before = answerBefore(own, lastAnswer);
		return before ? laterWords(before) : null;
	});
	/** Why the last answer here did not go through, while the question still shows. */
	const questionProblem = $derived(question ? (answering.problems.get(question.id) ?? null) : null);

	const progress = $derived(
		own && own.status === wishRef?.status
			? (own.progress ?? null)
			: wishRef && book?.wish?.id === wishRef.id && book.wish.status === wishRef.status
				? (book.progress ?? null)
				: null
	);
	/** In the library, but the own account in Audiobookshelf does not show it, as this tab knows. */
	const locked = $derived(book !== null && isLocked(book));
	/** The book this view unlocked just now: its sentence says it may take a minute. */
	let unlockedNow = $state<number | null>(null);
	/** Until then a pointer click on the new "Jetzt hören" is the second tap of a double tap. */
	let listenGuardUntil = 0;
	/** Unlocked in this tab, with the link the server gave then (`null`: none known). */
	const unlockedHere = $derived(
		book?.book_id != null && unlocked.has(book.book_id)
			? (unlocked.get(book.book_id) ?? null)
			: undefined
	);
	const standing = $derived(
		book
			? portalState(
					{
						owned: book.owned,
						status: takenNow ? takenNow.status : (wishRef?.status ?? null),
						progress: takenNow ? (takenNow.progress ?? null) : progress,
						releaseDate: book.release_date,
						locked,
						// The question the book knows decides; until its words are loaded, the hit's.
						asksYou: question
							? question.state === 'open'
							: wishAsks(own) || (wishRef?.asks_you ?? false)
					},
					i18n.locale
				)
			: null
	);
	// While locked no link at all: the account could not open it, not even the one in the
	// progress of someone else's request.
	const listenUrl = $derived(
		standing?.state === 'ready' && !locked
			? (book?.library_url ??
					unlockedHere ??
					progress?.library_url ??
					takenNow?.progress?.library_url ??
					null)
			: null
	);
	const releaseDate = $derived(
		book?.release_date && isUpcoming(book) && !isUndated(book.release_date)
			? formatDate(book.release_date, i18n.locale)
			: null
	);
	const problem = $derived(
		failure === null ? null : typeof failure === 'string' ? outcomeSentence(failure) : failure
	);
	const actions = $derived(
		bookActions({
			standing: openStanding(standing),
			mine,
			listen: listenUrl !== null,
			locked,
			unlocking: book?.book_id != null && unlocking.has(book.book_id),
			unlocked: unlockedHere !== undefined && unlockedNow === book?.book_id,
			releaseDate,
			releaseOpen: isUndated(book?.release_date),
			mayRequest,
			withdrawable: own !== null && mayWithdraw(own),
			busy: requesting.has(asin),
			notify: own?.notify_me ?? null,
			problem: problem ?? questionProblem,
			question: question ? asBookQuestion(question) : null,
			writing,
			answering: question ? (answering.busy.get(question.id) ?? null) : null,
			later
		})
	);
	const hint = $derived(actions.hint.map((sentence) => sentenceText(sentence, t)).join(' '));

	/**
	 * The tip under "Anfragen" (prototype-spec §12): on the first book without a state, once per
	 * account; it covers nothing. It goes with "Verstanden" or once asked, and does
	 * not come back on this book.
	 */
	let askTipFor = $state<string | null>(null);
	$effect(() => {
		if (actions.cta !== 'request' || !book) return;
		// Not before the account said what the person saw: this runs again once it did.
		if (!accountSettled(page.data.auth?.user)) return;
		const here = asin;
		untrack(() => {
			if (askTipFor === null && claimTip('ask', page.data.auth?.user)) askTipFor = here;
		});
	});
	const askTip = $derived(askTipFor === asin && actions.cta === 'request');

	function askTipSeen(): void {
		askTipFor = '';
		cta?.focus({ preventScroll: true });
	}
	/** "Danke!" and the thanks of the answer, in place of the hint. */
	const thanks = $derived(
		actions.thanks && question
			? thankYou(
					questionPart(question, actions.thanks === 'yes' ? 'thanksYes' : 'thanksNo'),
					t('portal.thanks')
				)
			: null
	);
	/** "Schreib zuerst deine Antwort.": the field says it is the one to fill in. */
	const emptyAnswer = $derived(
		actions.ask?.field === true &&
			hint !== '' &&
			hint === sentenceText({ key: 'portal.question.empty' }, t)
	);
	const steps = $derived(journey(standing, { approval: me.current?.requires_approval ?? true }));
	/**
	 * The facts of the pills and of the list beside the steps: while a question is open, and after
	 * its yes, what it offers (the abridged version, the radio play), as the prototype has them.
	 */
	const facts = $derived(
		book ? (actions.offer && question ? offerFacts(question, book) : book) : null
	);
	const pills = $derived(facts ? factPills(facts, t) : []);
	const samples = $derived(new Set(data?.samples ?? []));
	/** The edition the bookmark is kept under, if it is kept. */
	const savedAs = $derived(editions.find((edition) => watching.items[edition] !== undefined));

	// Whatever changed the request elsewhere (the toast's "Rückgängig", a request in a sheet
	// that closed meanwhile): load the own request that goes with it.
	$effect(() => {
		const ref = wishRef;
		untrack(() => {
			if (!data) return;
			if (ref === null || ref.mine === false || foreign === ref.id) {
				ownWish = null;
				return;
			}
			if (ownWish?.id === ref.id && ownWish.status === ref.status) return;
			void refreshOwn(ref.id);
		});
	});

	// The person's open questions, once per tab: a request "Geht gerade nicht" turned down is not
	// on the book any more, and only the answering store knows its question.
	$effect(() => {
		if (mayRequest) void ensureQuestions();
	});

	// An answer or an undo in this tab (here, on a card of "Meine Hörbücher", the toast's
	// "Rückgängig"): the own request again, as the answer left it. Until then the store's
	// question is the newer one (`bookQuestion`).
	$effect(() => {
		const turn = answering.changes;
		untrack(() => {
			const ref = wishRef;
			if (!data || turn === ownAt || !ownWish || ref === null || ownWish.id !== ref.id) return;
			void refreshOwn(ownWish.id);
		});
	});

	// "Ja, jetzt hören" answered elsewhere (a card): the request with the book of the library, for
	// its link. Answered here, the answer brought it along.
	$effect(() => {
		const asked = question;
		if (asked?.reason !== 'in_library' || asked.state !== 'answered' || asked.answer !== 'yes') {
			return;
		}
		untrack(() => {
			if (own !== null || taken?.id === asked.wish_id) return;
			const wanted = asin;
			void getWish(asked.wish_id).then(
				(found) => {
					if (alive && asin === wanted && found.status === 'fulfilled') taken = found;
				},
				() => {
					// Without it the book offers what it offers without the request.
				}
			);
		});
	});

	// Another question (answered, taken back, a new one): the field for the own words closes.
	let writingFor: number | null = null;
	$effect(() => {
		const id = question?.state === 'open' ? question.id : null;
		untrack(() => {
			if (id === writingFor) return;
			writingFor = id;
			writing = false;
			words = '';
		});
	});

	// The question opened again by the toast's "Rückgängig", or answered: where the button the
	// focus was on went away with it (the focus is nowhere then), the new light button takes it.
	let asking: boolean | null = null;
	$effect(() => {
		const now = actions.cta === 'answer';
		untrack(() => {
			const before = asking;
			asking = now;
			if (before === null || before === now) return;
			void tick().then(() => {
				const active = document.activeElement;
				if (!alive || (active && active !== document.body)) return;
				(cta?.isConnected ? cta : title)?.focus({ preventScroll: true });
			});
		});
	});

	// "Angefragt" went (withdrawn, undone, answered): the next one draws its check only when a
	// tap brings it again.
	let wasRequested = false;
	$effect(() => {
		const now = actions.cta === 'requested';
		untrack(() => {
			if (wasRequested && !now) drawCheck = false;
			wasRequested = now;
		});
	});

	// Downloads report their progress without events: look again while AudioARR works on it.
	const working = $derived(own !== null && busyStatuses.includes(own.status));
	$effect(() => {
		if (!working) return;
		const timer = setInterval(() => {
			if (ownWish) void refreshOwn(ownWish.id);
		}, 10_000);
		return () => clearInterval(timer);
	});

	$effect(() =>
		reloadOnLive(
			() => {
				const ref = wishRef;
				if (ref !== null && ownWish?.id === ref.id) void refreshOwn(ref.id, true);
				else void load(asin, true);
			},
			{
				filter: (event) =>
					wishRef !== null &&
					(event.wish_id === wishRef.id || (ownWish !== null && concerns(ownWish, event)))
			}
		)
	);

	/** Say a failure where the hint stands, and to screen readers. */
	function fail(next: RequestOutcome | Sentence): void {
		failure = next;
		if (problem) announce(sentenceText(problem, t));
	}

	function problemSentence(found: Problem): Sentence {
		if (found.status === null) return { key: 'error.network' };
		return found.message ? { text: found.message } : { key: 'portal.book.failed' };
	}

	/** "Anfragen". A double click asks once; closing the book meanwhile still asks. */
	async function ask(event: MouseEvent): Promise<void> {
		if (event.detail > 1 || actions.cta !== 'request' || !book) return;
		const wanted = asin;
		if (askTipFor !== null) askTipFor = '';
		failure = null;
		const result = await requestBook({
			asin: wanted,
			editions,
			title: book.title,
			wish: bookRequest(wanted, fold, foldBook),
			shown: () => alive && asin === wanted,
			onwish: (wish) => {
				if (!alive || asin !== wanted) return;
				ownWish = wish;
				grow += 1;
				drawCheck = true;
				// Closing the book now sends its cover to "Meine Hörbücher" (`lib/book/fly.ts`).
				armTabFlight(wanted);
			}
		});
		if (!alive || asin !== wanted) return;
		if (result.outcome === 'requested') return;
		if (result.outcome === 'owned' || result.outcome === 'exists') {
			// In the library or asked for already: the book says so once loaded again.
			void load(wanted);
			return;
		}
		fail(result.outcome);
	}

	/**
	 * "Freischalten": once, also after a double tap; closing the book meanwhile still unlocks.
	 * No toast and no "Rückgängig": an unlock is never taken back. "Jetzt hören" takes the place
	 * of the button and the focus, and screen readers hear that it may take a minute.
	 */
	async function unlockHere(event: MouseEvent): Promise<void> {
		if (event.detail > 1 || actions.cta !== 'unlock' || !book || book.book_id === null) return;
		const wanted = asin;
		failure = null;
		const result = await unlock(book.book_id);
		if (!alive || asin !== wanted) return;
		if (!result.unlocked) {
			fail(unlockProblem(result.problem));
			// No longer in the library: the book loads again and offers "Anfragen".
			if (result.problem.status === 409) void load(wanted);
			return;
		}
		unlockedNow = book?.book_id ?? null;
		listenGuardUntil = performance.now() + SHIELD_MS;
		announce(t('portal.book.unlocked'));
		await tick();
		(cta?.isConnected ? cta : title)?.focus({ preventScroll: true });
	}

	/** "Anfrage zurückziehen", at once: the toast offers "Rückgängig". */
	async function withdraw(): Promise<void> {
		if (!own || !book || withdrawing) return;
		const wanted = asin;
		withdrawing = true;
		failure = null;
		const refused = await withdrawRequest({
			asin: wanted,
			editions,
			id: own.id,
			title: book.title,
			// "Rückgängig" in the toast brings "Angefragt" back: its check draws again.
			onchange: (wish) => {
				if (alive && asin === wanted && openStatuses.includes(wish.status)) drawCheck = true;
			}
		});
		withdrawing = false;
		if (!alive || asin !== wanted) return;
		if (refused) {
			fail(problemSentence(refused));
			void load(wanted);
			return;
		}
		ownWish = null;
		// The link is gone with the request: the focus goes to "Anfragen" (prototype).
		await tick();
		cta?.focus({ preventScroll: true });
	}

	/**
	 * The yes (the light button) or the no (the ghost under it) of the question. "Antworten" to an
	 * admin's own question opens the field first, and the light button sends from it. A double
	 * tap answers once. Afterwards the focus goes to the light button, which says what the
	 * request is now (prototype); a failure stands where the hint stands.
	 */
	async function answerHere(event: MouseEvent, choice: QuestionAnswer): Promise<void> {
		const asked = question;
		if (event.detail > 1 || !asked || !book || actions.cta !== 'answer' || actions.ask?.busy) {
			return;
		}
		const ownWords = asked.reason === 'own_question' && choice === 'yes';
		if (ownWords && !writing) {
			writing = true;
			await tick();
			field?.focus();
			return;
		}
		const wanted = asin;
		failure = null;
		const done = await answer(asked, choice, {
			text: ownWords ? words : null,
			editions,
			focusAfterUndo: () => (cta?.isConnected ? cta : title),
			// The book stays: a question that settled meanwhile is said here, not in a toast.
			stays: () => alive && asin === wanted
		});
		if (!alive || asin !== wanted) return;
		if (!done) {
			// Said where the hint stands, also once the question is gone (409: what is true now shows).
			failure = answering.problems.get(asked.id) ?? null;
			if (ownWords && words.trim() === '') field?.focus();
			return;
		}
		const after = askedWish(done.wish, asked);
		if (asked.reason === 'in_library' && choice === 'yes' && after?.status === 'fulfilled') {
			taken = after;
		}
		await tick();
		(cta?.isConnected ? cta : title)?.focus({ preventScroll: true });
	}

	/** "Antwort ändern": the answer is taken back and the question open again, focus on its yes. */
	async function changeHere(event: MouseEvent): Promise<void> {
		const asked = question;
		if (event.detail > 1 || !asked || answering.reopening.has(asked.id)) return;
		const wanted = asin;
		failure = null;
		const open = await reopen(asked, { editions });
		if (!alive || asin !== wanted) return;
		if (!open) {
			failure = answering.problems.get(asked.id) ?? null;
			// The answer stands for good and "Antwort ändern" went with the focus on it.
			await tick();
			const active = document.activeElement;
			if (!active || active === document.body) {
				(cta?.isConnected ? cta : title)?.focus({ preventScroll: true });
			}
			return;
		}
		await tick();
		(cta?.isConnected ? cta : title)?.focus({ preventScroll: true });
	}

	/** "Für später merken" / "Gemerkt". */
	async function save(): Promise<void> {
		if (!book || saving) return;
		saving = true;
		failure = null;
		try {
			const kept = await toggleSave(savedAs ?? book.asin);
			announce(t(kept ? 'portal.saved' : 'portal.book.unsaved'));
		} catch (cause) {
			fail(
				problemOf(cause).status === null ? { key: 'error.network' } : { key: 'portal.saveFailed' }
			);
		} finally {
			saving = false;
		}
	}

	function seriesDone(wish: Wish, name: string): void {
		const wanted = asin;
		// The book may be one of the volumes: load again to show its request, and after
		// "Rückgängig" to show that it has none.
		const reload = (): void => {
			if (alive && asin === wanted) void load(wanted);
		};
		seriesRequested({ wish, name, onundo: reload });
		reload();
	}

	function seriesLabel(series: CatalogHit['series'][number]): string {
		return series.position
			? t('edition.seriesVolume', { series: series.name, position: series.position })
			: series.name;
	}

	/**
	 * The page fades in where a navigation in the app opens it (`MOTION.pageIn`). Loaded with the
	 * document (a link from outside, a reload) it stands at once, and in the sheet, which slides,
	 * it does not fade.
	 */
	function enter(_node: Element, page: boolean): TransitionConfig {
		if (!page || !cameByNavigation()) return { duration: 0 };
		return {
			...transitionOf('pageIn'),
			css: (progress) => `opacity: ${progress}; transform: translateY(${(1 - progress) * 18}px);`
		};
	}

	/**
	 * What the light button stands for; "Jetzt hören" is a link, the state a word. One button for
	 * all of them, so that the focus stays on it when it turns from one into another (the
	 * question answered, or open again).
	 */
	const BUTTON: ReadonlySet<CtaKind> = new Set([
		'request',
		'busy',
		'requested',
		'unlock',
		'unlocking',
		'answer'
	]);

	const onStage = 'underline decoration-scrim-fg/40 underline-offset-3 hover:decoration-scrim-fg';
	const ghost =
		'relative inline-flex h-button items-center justify-center gap-2 rounded-button border border-scrim-fg/30 px-4.5 font-semibold text-scrim-fg hover:border-scrim-fg/60';
	/** "Anfrage zurückziehen" and "Antwort ändern": underlined words on the stage. */
	const textButton =
		'inline-flex min-h-11 items-center justify-self-center px-2 text-sm font-semibold text-on-stage underline underline-offset-3';
	/**
	 * The light button: it gives under the finger (`MOTION.press`) and changes its colours in
	 * `MOTION.done` when it turns "Angefragt"; while it can be pressed, under a mouse in
	 * `MOTION.hover` (prototype `.cta`).
	 */
	const light =
		'relative inline-flex h-button items-center justify-center gap-2.5 overflow-hidden rounded-button px-7 text-[1.0625rem] font-bold [transition:scale_var(--motion-press)_var(--motion-ease-answer),background-color_var(--motion-done)_var(--motion-ease-standard),color_var(--motion-done)_var(--motion-ease-standard)]';
	const paper =
		'bg-accent text-accent-fg hover:bg-[color-mix(in_srgb,var(--accent)_88%,var(--accent-fg))] active:scale-[.97] [@media(hover:hover)]:[transition-duration:var(--motion-press),var(--motion-hover),var(--motion-hover)]';
	const ghostGround =
		'inline-flex h-button items-center justify-center gap-2 rounded-button border border-fg/30 px-4.5 font-semibold text-fg hover:border-fg/60';
	const heading = $derived<'h2' | 'h3'>(sheet ? 'h3' : 'h2');
</script>

<div
	bind:this={root}
	data-book-page={wide ? '' : undefined}
	class={[wide && '-mx-4 -mt-6 desktop:-mx-8']}
>
	{#key asin}
		<div in:enter|global={wide}>
			<section
				aria-labelledby={book ? titleId : undefined}
				aria-busy={book ? undefined : 'true'}
				class={[
					'on-cover bg-stage px-5 pt-2.5 pb-5.5 text-scrim-fg',
					sheet && 'rounded-t-sheet',
					wide && 'desktop:px-12 desktop:pt-6.5 desktop:pb-11'
				]}
				style:background-color={tint}
			>
				{#if sheet}
					<div
						class="mx-auto mb-2.5 h-1.25 w-10 rounded-[3px] bg-scrim-fg/35"
						aria-hidden="true"
					></div>
				{/if}
				<div
					class={[
						'grid',
						wide &&
							'mx-auto max-w-[73.75rem] desktop:grid-cols-[clamp(12.5rem,22vw,18.75rem)_minmax(0,1fr)] desktop:items-end desktop:gap-[clamp(1.75rem,3.5vw,3rem)]'
					]}
				>
					{#if wide}
						<button
							type="button"
							onclick={onclose}
							class="col-span-full mb-3.5 inline-flex h-11 items-center gap-2 justify-self-start font-semibold text-scrim-fg/88"
						>
							<ArrowLeft class="size-4.5" aria-hidden="true" />
							{t('common.back')}
						</button>
					{/if}

					{#if book}
						<div
							{@attach coverSlot}
							data-big-cover
							class={[
								'mx-auto mt-4.5 mb-5 aspect-square w-47 overflow-hidden rounded-panel bg-scrim-ink/30 outline outline-scrim-fg/14',
								wide && 'desktop:m-0 desktop:w-full',
								landing && 'opacity-0'
							]}
						>
							{#if book.cover_url && !coverFailed}
								<img
									src={book.cover_url}
									alt=""
									referrerpolicy="no-referrer"
									onerror={() => (coverFailed = true)}
									class="size-full object-cover"
								/>
							{:else}
								<div class="grid size-full place-items-center text-scrim-fg/60" aria-hidden="true">
									<BookAudio class="size-1/3" />
								</div>
							{/if}
						</div>

						<div class={['min-w-0 text-center', wide && 'desktop:@container desktop:text-left']}>
							{#if book.series.length > 0}
								<p
									class={[
										'flex flex-wrap justify-center gap-x-3 text-[0.8125rem] font-semibold text-on-stage',
										wide && 'desktop:justify-start'
									]}
								>
									{#each book.series as series (series.asin ?? series.name)}
										{#if series.asin}
											<a href={seriesHref(series.asin, book.language)} class={onStage}>
												{seriesLabel(series)}
											</a>
										{:else}
											<span>{seriesLabel(series)}</span>
										{/if}
									{/each}
								</p>
							{/if}
							<svelte:element
								this={sheet ? 'h2' : 'h1'}
								bind:this={title}
								id={titleId}
								tabindex="-1"
								class={[
									'mt-1 title-page outline-none',
									wide &&
										'desktop:mt-1.5 desktop:text-[clamp(2.5rem,10.5cqi,4.875rem)] desktop:leading-[.96] desktop:tracking-[-0.03em]'
								]}
							>
								{book.title}
							</svelte:element>
							{#if book.authors.length > 0 || book.narrators.length > 0}
								<p
									class={[
										'mt-2 text-[0.9375rem] text-scrim-fg/88',
										wide && 'desktop:mt-3 desktop:text-lg'
									]}
								>
									{#if book.authors.length > 0}
										{t('discover.book.by')}
										{#each book.authors as author, index (author)}{index > 0 ? ', ' : ''}<a
												href={authorHref(author, book.language)}
												class={onStage}>{author}</a
											>{/each}{#if book.narrators.length > 0},{/if}
									{/if}
									{#if book.narrators.length > 0}
										{t('discover.book.readBy')}
										{#each book.narrators as narrator, index (narrator)}{index > 0 ? ', ' : ''}<a
												href={narratorHref(narrator, book.language)}
												class={onStage}>{narrator}</a
											>{/each}
									{/if}
								</p>
							{/if}
							{#if pills.length > 0}
								<ul
									class={[
										'mt-3.5 flex flex-wrap justify-center gap-1.5',
										wide && 'desktop:mt-4.5 desktop:justify-start'
									]}
								>
									{#each pills as pill (pill)}
										<li
											class={[
												'rounded-full bg-scrim-ink/22 px-2.5 py-1 text-[0.8125rem] font-semibold',
												wide && 'desktop:px-3 desktop:py-[0.3125rem] desktop:text-sm'
											]}
										>
											{pill}
										</li>
									{/each}
								</ul>
							{/if}

							{@render actionsBlock(book)}
						</div>
					{:else}
						<!-- Loading: the stage, a cover and three lines, standing still. -->
						<div
							{@attach coverSlot}
							class={[
								'mx-auto mt-4.5 mb-5 aspect-square w-47 rounded-panel bg-scrim-fg/10',
								wide && 'desktop:m-0 desktop:w-full',
								landing && 'opacity-0'
							]}
							aria-hidden="true"
						></div>
						<div class={['grid justify-items-center gap-3', wide && 'desktop:justify-items-start']}>
							{#if loadProblem}
								<p id={titleId} role="alert" class="max-w-prose text-[0.9375rem]">
									{t(loadProblem === 'offline' ? 'error.network' : 'portal.book.failed')}
								</p>
								<button
									type="button"
									onclick={() => {
										loadProblem = null;
										void load(asin);
									}}
									class={ghost}
								>
									{t('portal.book.retry')}
								</button>
							{:else}
								<span class="h-3 w-32 rounded-full bg-scrim-fg/10" aria-hidden="true"></span>
								<span class="h-9 w-56 max-w-full rounded-md bg-scrim-fg/10" aria-hidden="true"
								></span>
								<span class="h-4 w-44 rounded-full bg-scrim-fg/10" aria-hidden="true"></span>
								<p id={titleId} class="sr-only">{t('portal.book.loading')}</p>
							{/if}
						</div>
					{/if}
				</div>
			</section>

			{#if data && book}
				<div class={['px-5', wide && 'desktop:px-12']}>
					<div class={['mx-auto grid w-full', wide && 'max-w-[73.75rem]']}>
						{#if actions.fold}
							<RequestFold bind:fold bind:open={foldOpen} book={foldBook} {wide} />
						{/if}
						{#if actions.journey}
							<Journey journey={steps} {heading} {wide} {grow} />
						{/if}
						<BookMore
							{data}
							facts={facts ?? book}
							own={mine && standing?.state !== 'ready' ? own : null}
							{wide}
							{heading}
							onownchange={(wish) => (ownWish = wish)}
							onseries={seriesDone}
						/>
						{#if sheet}
							<button type="button" onclick={onclose} class={[ghostGround, 'mt-6 w-full']}>
								{t('portal.book.close')}
							</button>
						{/if}
					</div>
				</div>
			{:else if sheet}
				<div class="px-5">
					<button type="button" onclick={onclose} class={[ghostGround, 'mt-6 w-full']}>
						{t('portal.book.close')}
					</button>
				</div>
			{/if}
			<!-- Room at the end, so that the toast never covers the last thing. -->
			<div class={sheet ? 'h-38' : 'h-14 desktop:h-16'} aria-hidden="true"></div>
		</div>
	{/key}
</div>

{#snippet actionsBlock(book: NonNullable<typeof data>['book'])}
	<div
		class={[
			'mt-5 grid gap-2.5',
			wide && 'desktop:mt-6.5 desktop:flex desktop:flex-wrap desktop:items-center desktop:gap-3'
		]}
	>
		{#if actions.ask && question}
			<!-- The question above its answers: why it asks, then the question (prototype-spec §5.3). -->
			<div
				class={[
					'grid justify-items-center gap-1.5 text-center',
					wide && 'desktop:basis-full desktop:justify-items-start desktop:text-left'
				]}
			>
				<!--
					On the stage amber words would not stand out enough from every cover colour: the
					words in white on the scrim, as the fact pills, and the amber in a dot before them,
					as the state words on a stage.
				-->
				<p
					class="inline-flex items-center gap-1.5 rounded-full bg-scrim-ink/22 px-2.5 py-1 text-[0.8125rem] font-bold text-scrim-fg"
				>
					<span class="size-1.75 shrink-0 rounded-full bg-warn" aria-hidden="true"></span>
					{questionPart(question, 'pill')}
				</p>
				<p
					id={`${ownId}-ask`}
					class={[
						'text-base leading-[1.4] text-pretty text-scrim-fg',
						wide && 'desktop:max-w-[52ch]'
					]}
				>
					{questionText(question)}
				</p>
			</div>
			{#if actions.ask.field}
				<label
					class={[
						'mt-1 grid gap-1.5 text-left text-sm font-semibold',
						wide && 'desktop:max-w-[52ch] desktop:basis-full'
					]}
				>
					{t('questions.answerPlaceholder')}
					<textarea
						bind:this={field}
						bind:value={words}
						required
						maxlength={ANSWER_MAX_LENGTH}
						aria-invalid={emptyAnswer ? 'true' : undefined}
						aria-describedby={hint ? `${ownId}-hint` : undefined}
						class="h-24 resize-none rounded-panel border border-scrim-fg/30 bg-scrim-ink/22 px-3 py-2.5 text-base font-normal text-scrim-fg"
					></textarea>
				</label>
			{/if}
		{/if}

		{#if BUTTON.has(actions.cta)}
			{@const asks = actions.cta === 'answer'}
			{@const done = actions.cta === 'requested'}
			{@const unlocks = actions.cta === 'unlock' || actions.cta === 'unlocking'}
			{@const busy =
				actions.cta === 'busy' || actions.cta === 'unlocking' || actions.ask?.busy === 'yes'}
			{@const waits = done || (asks && actions.ask?.busy != null)}
			<button
				type="button"
				bind:this={cta}
				data-book-cta
				onclick={asks ? (event) => answerHere(event, 'yes') : unlocks ? unlockHere : ask}
				aria-disabled={waits ? 'true' : undefined}
				aria-busy={busy ? 'true' : undefined}
				aria-describedby={asks ? `${ownId}-ask` : undefined}
				class={[light, done ? 'cursor-default bg-scrim-ink/22 text-scrim-fg' : paper]}
			>
				<span
					class={[
						'absolute size-5.5 rounded-full border-[2.5px] border-accent-fg/20 border-t-accent-fg [animation-duration:var(--motion-spin)]',
						busy ? 'animate-spin' : 'opacity-0'
					]}
					aria-hidden="true"
				></span>
				<!--
					The prototype's check, drawn from its short stroke to its long one (`draw-check`,
					routes/layout.css) when "Angefragt" answers a tap here; else it stands.
				-->
				{#if done}
					<svg
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="2.6"
						stroke-linecap="round"
						stroke-linejoin="round"
						aria-hidden="true"
						class={['size-5.5', drawCheck && 'draw-check']}
					>
						<path d="M5 12.5l4.5 4.5L19 7.5" />
					</svg>
				{/if}
				<!-- The words stay while the spinner turns, so that the button keeps its width. -->
				<span
					class={[
						'transition-opacity duration-(--motion-label) ease-(--motion-ease-standard)',
						busy && 'opacity-0'
					]}
					aria-hidden={busy ? 'true' : undefined}
				>
					{#if asks && question}
						{actions.ask?.light === 'send' ? t('questions.send') : questionPart(question, 'yes')}
					{:else if actions.label}
						{t(actions.label)}
					{/if}
				</span>
				{#if busy}
					<span class="sr-only">
						{t(
							asks
								? 'portal.question.sending'
								: unlocks
									? 'portal.book.unlocking'
									: 'portal.book.requesting'
						)}
					</span>
				{/if}
			</button>
		{:else if actions.cta === 'listen' && listenUrl}
			<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -- Audiobookshelf -->
			<a
				href={listenUrl}
				target="_blank"
				rel="external noopener noreferrer"
				onclick={(event) => {
					// The link takes the place of "Freischalten": a double tap must not open it.
					if (event.detail > 0 && performance.now() < listenGuardUntil) event.preventDefault();
				}}
				bind:this={cta}
				data-book-cta
				class={[light, paper]}
			>
				{#if actions.label}{t(actions.label)}{/if}
				<ExternalLink class="size-4.5" aria-hidden="true" />
			</a>
		{:else if actions.cta === 'state' && standing}
			<p class={['flex min-h-11 items-center justify-center', wide && 'desktop:justify-start']}>
				<StateWord {standing} large />
			</p>
		{/if}
		{#if askTip}
			<!-- Right under "Anfragen", covering nothing; from 900px it takes a line of its own. -->
			<div
				data-tip="ask"
				class={[
					// The arrow points up at the button: a turned square of the tip's colour.
					"relative mt-1.5 rounded-[0.875rem] bg-accent px-3.5 py-3 text-left text-sm text-accent-fg before:absolute before:-top-1.5 before:left-1/2 before:-ml-1.75 before:size-3.5 before:rotate-45 before:bg-accent before:content-['']",
					wide &&
						'desktop:mr-[calc(100%-min(28rem,100%))] desktop:w-[min(28rem,100%)] desktop:before:left-10 desktop:before:ml-0'
				]}
			>
				<b class="mb-0.5 block text-[0.9375rem]">{t('tip.ask.title')}</b>
				{t('tip.ask.text')}
				<br />
				<button
					type="button"
					onclick={askTipSeen}
					class="mt-2 min-h-button-sm rounded-button bg-accent-fg px-3.5 font-bold text-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent-fg"
				>
					{t('tip.understood')}
				</button>
			</div>
		{/if}
		{#if actions.ask && question}
			<!-- The no of the question, as a ghost under the light button (beside it from 900px). -->
			{@const turning = actions.ask.busy === 'no'}
			<button
				type="button"
				onclick={(event) => answerHere(event, 'no')}
				aria-disabled={actions.ask.busy ? 'true' : undefined}
				aria-busy={turning ? 'true' : undefined}
				class={ghost}
			>
				<span
					class={[
						'absolute size-5 rounded-full border-2 border-scrim-fg/25 border-t-scrim-fg [animation-duration:var(--motion-spin)]',
						turning ? 'animate-spin' : 'opacity-0'
					]}
					aria-hidden="true"
				></span>
				<span class={turning ? 'opacity-0' : undefined} aria-hidden={turning ? 'true' : undefined}>
					{questionPart(question, 'no')}
				</span>
				{#if turning}<span class="sr-only">{t('portal.question.sending')}</span>{/if}
			</button>
		{/if}

		{#if actions.save}
			<button
				type="button"
				onclick={save}
				aria-pressed={savedAs !== undefined}
				aria-disabled={saving ? 'true' : undefined}
				class={ghost}
			>
				<Bookmark
					class="size-4.5"
					fill={savedAs !== undefined ? 'currentColor' : 'none'}
					aria-hidden="true"
				/>
				{t(savedAs !== undefined ? 'portal.saved' : 'portal.saveForLater')}
			</button>
		{/if}

		{#if !actions.ask && !book.owned && samples.has(book.asin)}
			<!-- "Hörprobe", to hear the narrator before asking; not beside the answers of a question. -->
			<div class={['grid', wide && 'desktop:order-2']}>
				<SampleButton asin={book.asin} cover />
			</div>
		{/if}

		{#if hint}
			<p
				id={`${ownId}-hint`}
				class={[
					'mt-0.5 text-center text-[0.9375rem] text-balance text-on-stage',
					wide && 'desktop:order-3 desktop:ml-1 desktop:basis-full desktop:text-left'
				]}
			>
				{hint}
			</p>
		{/if}

		{#if thanks || actions.change}
			<!-- Just answered: "Danke!" and its thanks where the hint stands, and "Antwort ändern". -->
			<div
				class={[
					'grid justify-items-center',
					wide &&
						'desktop:order-3 desktop:ml-1 desktop:flex desktop:basis-full desktop:flex-wrap desktop:items-center desktop:gap-x-3'
				]}
			>
				{#if thanks}
					<p
						class={[
							'mt-0.5 text-center text-[0.9375rem] text-balance text-on-stage',
							wide && 'desktop:text-left'
						]}
					>
						{#if thanks.lead}<b class="font-bold text-scrim-fg">{thanks.lead}</b>{/if}
						{thanks.text}
					</p>
				{/if}
				{#if actions.change}
					<button
						type="button"
						onclick={changeHere}
						aria-disabled={question && answering.reopening.has(question.id) ? 'true' : undefined}
						class={[textButton, wide && 'desktop:px-1']}
					>
						{t('questions.change')}
					</button>
				{/if}
			</div>
		{/if}

		<!-- After the hint on phones (prototype), right after the button from 900px. -->
		{#if actions.withdraw}
			<button
				type="button"
				onclick={withdraw}
				aria-disabled={withdrawing ? 'true' : undefined}
				class={[textButton, wide && 'desktop:order-1 desktop:px-1']}
			>
				{t('portal.book.withdraw')}
			</button>
		{/if}
	</div>
{/snippet}
