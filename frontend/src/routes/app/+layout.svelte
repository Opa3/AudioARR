<script lang="ts">
	import { afterNavigate, goto, onNavigate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { badge, forgetBadge, refreshBadge } from '#lib/app/badge.svelte.ts';
	import { loadMe } from '#lib/app/me.svelte.ts';
	import { tabOf, type Tab } from '#lib/app/tabs.ts';
	import BookSheet from '#lib/book/BookSheet.svelte';
	import {
		fadeOutPage,
		fadeOutView,
		flyToTab,
		noteNavigation,
		takeTabFlight
	} from '#lib/book/fly.ts';
	import { forgetWishes } from '#lib/book/known.svelte.ts';
	import {
		closeBook,
		desktop,
		focusable,
		focusBookInView,
		linkToBook,
		openBookLinks,
		takeOpener,
		viewHeading
	} from '#lib/book/open.svelte.ts';
	import { tapShield as shield } from '#lib/book/shield.ts';
	import BrandMark from '#lib/components/BrandMark.svelte';
	import { bookHref } from '#lib/discover/links.ts';
	import { closeSearch, navigated } from '#lib/discover/searching.ts';
	import { t, type MessageKey } from '#lib/i18n/index.svelte.ts';
	import { reloadOnLive } from '#lib/live.ts';
	import { forgetAnswers, leaveMine } from '#lib/mine/answering.svelte.ts';
	import { scrollBehavior } from '#lib/motion.ts';
	import Toast from '#lib/portal/Toast.svelte';
	import Cart from '#lib/shelf/Cart.svelte';
	import { look } from '#lib/theme.svelte.ts';
	import {
		closeStory,
		mineAfterStory,
		storyKeyOf,
		storyToMine,
		takeMineFocus,
		takeStoryOpener
	} from '#lib/recap/open.svelte.ts';
	import {
		forgetRecap,
		holdRecap,
		recap,
		settleOffers,
		storyEnded
	} from '#lib/recap/recap.svelte.ts';
	import Story from '#lib/recap/Story.svelte';
	import Intro from '#lib/tour/Intro.svelte';
	import {
		closeIntro,
		introOf,
		offerIntro,
		openIntro,
		takeIntroOpener
	} from '#lib/tour/intro.svelte.ts';
	import { samePage } from '#lib/tour/steps.ts';
	import Tip from '#lib/tour/Tip.svelte';
	import { tips } from '#lib/tour/tips.svelte.ts';
	import { loadWatching } from '#lib/watchlist/watching.svelte.ts';
	import { Compass, GraduationCap, LibraryBig, UserRound } from '@lucide/svelte';
	import { tick, untrack } from 'svelte';
	import type { LayoutProps } from './$types';

	let { children, data }: LayoutProps = $props();

	// The request app (docs/portal.md): its own frame, without the admin navigation. The login
	// page has none at all.
	const bare = $derived(page.url.pathname === resolve('/app/login'));
	const user = $derived(data.auth?.user ?? null);

	// "Merken" and "Serie folgen" on every page share what the person watches (AP-182).
	$effect(() => {
		void loadWatching(user);
	});

	// Approval and room left, once per login (the steps of a book, the sentence after a limit).
	// What this tab learnt about requests was someone else's after another login.
	let login: string | null = null;
	$effect(() => {
		const who = user?.name ?? null;
		if (who !== login) {
			// The first login of this tab finds nothing to forget; the answers would lose the visit
			// "Meine Hörbücher" just started.
			if (login !== null) forgetAnswers();
			login = who;
			forgetWishes();
			// Logged out: "Seit deinem letzten Besuch" goes too. Entdecken loads it anew for the
			// next login (`visitRecap`, which also forgets the one before).
			if (who === null) forgetRecap();
		}
		void loadMe(who);
	});

	// The number on "Meine Hörbücher": questions to the person and what arrived. Kept current by
	// the live events (a question is asked, answered or withdrawn: `wish.`; a book arrived:
	// `import.`).
	$effect(() => {
		if (bare || !user) {
			forgetBadge();
			return;
		}
		void refreshBadge();
		return reloadOnLive(() => void refreshBadge(), { kinds: ['wish.', 'import.'] });
	});

	// New here: the introduction offers itself once, on the start page, while nothing else lies
	// over it (docs/einfuehrung.md).
	const onStart = $derived(samePage(page.url.pathname, resolve('/app')));
	$effect(() => {
		if (bare || !user || !onStart) return;
		untrack(() =>
			offerIntro(
				user,
				() =>
					samePage(page.url.pathname, resolve('/app')) &&
					!page.state.book &&
					!page.state.story &&
					introOf(page.state) === null
			)
		);
	});

	// A book over the view, on phones (docs/oberflaeche.md#request-app-nutzer): a tap on a link
	// to a book anywhere in the frame opens it as a sheet with an entry of its own in the history
	// (`openBookLinks`), so that Back closes it. From 900px the link goes to the book's page.
	const sheetAsin = $derived(bare ? null : (page.state.book ?? null));

	// The second tap of a double tap does not act on the book that just opened, nor on what lay
	// under the book that just closed (or the search, "Zurück zu „Entdecken“"); "Rückgängig" on
	// the toast works at once.

	/** A click that is the rest of the tap that opened or closed the book or the story does nothing. */
	function strayClick(event: MouseEvent): void {
		const target = event.target instanceof Element ? event.target : null;
		const stray = shield.blocks({
			inLayer: target?.closest('[data-book-layer], [data-story-layer]') != null,
			onToast: target?.closest('[data-toast]') != null,
			detail: event.detail
		});
		if (!stray) return;
		event.preventDefault();
		event.stopPropagation();
	}

	// X, "Schließen", the scrim and Esc go back once: the history takes the sheet away. Until
	// it did, another of them does not go back a second time.
	let closing = false;
	function close(): void {
		if (closing) return;
		closing = true;
		closeBook();
	}

	/**
	 * The book whose page takes its sheet's place once the sheet's entry is gone (the window grew
	 * to 900px while the sheet lay over the view).
	 */
	let pageAfterSheet: string | null = null;

	let shownAsin: string | null = null;
	/** The view under the sheet: a close that led somewhere else gives no focus back. */
	let viewHref = '';
	$effect(() => {
		const asin = sheetAsin;
		untrack(() => {
			closing = false;
			if (asin !== null && asin !== shownAsin) shield.guard();
			if (asin !== null && shownAsin === null) viewHref = page.url.href;
			if (asin === null && shownAsin !== null) {
				// Asked for in the sheet: its cover flies to "Meine Hörbücher" while the sheet goes
				// down (its book is still there for the slide).
				const flies = takeTabFlight(shownAsin);
				if (pageAfterSheet !== null) {
					// No tap closed it, and the focus goes to the page's title.
					const next = pageAfterSheet;
					pageAfterSheet = null;
					takeOpener();
					void goto(bookHref(next));
				} else {
					if (flies) {
						const asin = shownAsin;
						void flyToTab(asin, document.querySelector('[data-book-layer] [data-big-cover]')).then(
							(landed) => landed && tips.land(asin)
						);
					}
					shield.shield();
					focusAfterClose(shownAsin);
				}
			}
			shownAsin = asin;
		});
	});

	/**
	 * When the sheet closed and the focus was in it (or nowhere), the focus goes back to the
	 * cover that opened it, if it is still there; else to a link to that book in the view, else
	 * to the view's heading. The view does not scroll for it. A close that led to another page
	 * leaves the focus to that page.
	 */
	function focusAfterClose(asin: string): void {
		const opener = takeOpener();
		if (page.url.href !== viewHref) return;
		const active = document.activeElement;
		if (active && active !== document.body && !active.closest('[data-book-layer]')) return;
		const target = focusable(opener) ? opener : (linkToBook(asin, opener) ?? viewHeading());
		target?.focus({ preventScroll: true });
	}

	// The window grew to 900px while a book lay over the view: its page takes the sheet's place.
	// Back takes the sheet's entry away first, then the page gets an entry of its own. Put into
	// the sheet's entry instead, the page would share the view's place in the router's history,
	// and Back or "Zurück" from it would change the address but leave the page on screen.
	$effect(() => {
		if (sheetAsin === null || !desktop.current || pageAfterSheet !== null || closing) return;
		pageAfterSheet = sheetAsin;
		close();
	});

	// "Seit deinem letzten Besuch" (prototype-spec §10, `lib/recap/`): a tap on a circle on
	// Entdecken opens the story over the view with an entry of its own in the history
	// (`page.state.story`), so that Back closes it, as the sheet of a book. It shows once the
	// recap has that circle; loads wait while it shows. A 401 leads to the login page, where the
	// frame has no layers, and so it closes too.
	const storyKey = $derived(bare ? null : storyKeyOf(page.state));
	const storyShown = $derived(
		storyKey !== null && (recap.current?.items.some((item) => item.key === storyKey) ?? false)
	);

	$effect(() => {
		const open = storyShown;
		untrack(() => holdRecap(open));
	});

	// X, Esc, the backdrop and forward past the summary go back once, until the entry is gone.
	let storyClosing = false;
	function endStory(): void {
		if (storyClosing) return;
		storyClosing = true;
		closeStory();
	}

	// "Zu meinen Hörbüchern" on the summary: the story's entry goes, "Meine Hörbücher" follows.
	function storyMine(focusHeading: boolean): void {
		if (storyClosing) return;
		storyClosing = true;
		storyToMine(focusHeading);
	}
	$effect(() => {
		if (storyKey === null) storyClosing = false;
	});

	// A circle the recap no longer has (another login, a load that brought other items): its
	// entry goes again.
	$effect(() => {
		if (storyKey === null || recap.current === null || storyShown) return;
		untrack(endStory);
	});

	let storyWas: string | null = null;
	/** Where the circle that opened the story stood among the circles. */
	let storyPlace = -1;
	$effect(() => {
		const key = storyShown ? storyKey : null;
		untrack(() => {
			if (key !== null && storyWas === null) {
				shield.guard();
				storyPlace = recapCircles().findIndex((circle) => circle.dataset.recapKey === key);
			}
			if (key === null && storyWas !== null) {
				shield.shield();
				settleOffers();
				storyEnded();
				// To "Meine Hörbücher": its heading gets the focus once the router is there.
				if (mineAfterStory() === null) focusAfterStory(storyWas);
			}
			storyWas = key;
		});
	});

	/** The circles of "Seit deinem letzten Besuch" in the view, in their order. */
	function recapCircles(): HTMLElement[] {
		return [...document.querySelectorAll<HTMLElement>('main [data-recap-key]')];
	}

	/**
	 * When the story closed and the focus was in it (or nowhere), it goes back to the circle that
	 * opened it, else to that circle in the view, else to the circle now in its place (an offer
	 * declined in the story has none), else to the view's heading. The view does not scroll for
	 * it.
	 */
	function focusAfterStory(key: string): void {
		const opener = takeStoryOpener();
		const active = document.activeElement;
		if (active && active !== document.body && !active.closest('[data-story-layer]')) return;
		const circles = recapCircles();
		const circle =
			circles.find((found) => found.dataset.recapKey === key) ??
			(storyPlace < 0 ? null : (circles[Math.min(storyPlace, circles.length - 1)] ?? null));
		const target = focusable(opener) ? opener : focusable(circle) ? circle : viewHeading();
		target?.focus({ preventScroll: true });
	}

	// The introduction (`lib/tour/intro.svelte.ts`): over the page with an entry of its own in the
	// history (`page.state.intro`), so that Back closes it, as the story. When it closed with the
	// focus in it (or nowhere), the focus goes back to the button that opened the help, else to
	// the view's heading.
	const introMode = $derived(bare ? null : introOf(page.state));

	let introClosing = false;
	function endIntro(): void {
		if (introClosing) return;
		introClosing = true;
		closeIntro();
	}

	let introWas: string | null = null;
	$effect(() => {
		const mode = introMode;
		untrack(() => {
			if (mode === null) introClosing = false;
			if (mode === null && introWas !== null) {
				shield.shield();
				const opener = takeIntroOpener();
				const active = document.activeElement;
				if (!active || active === document.body || active.closest('[data-intro-layer]')) {
					const target = focusable(opener) ? opener : viewHeading();
					target?.focus({ preventScroll: true });
				}
			}
			introWas = mode;
		});
	});

	// The page of a book takes the whole width beside the side bar, as the prototype's: its stage
	// runs to the window's edge and centres what it holds (`BookView`). Other views keep 76rem.
	const bookPage = $derived(page.route.id === '/app/books/[asin]');

	// From 900px a book is a page: after Back from it the focus goes to that book in the view
	// once its covers are there, until then to the view's heading, as when a sheet closes.
	afterNavigate(({ from, to, type }) => {
		// Closing the search went back in the history: what waits for that goes on.
		navigated();
		// "Zu meinen Hörbüchern" on the story's summary, with the focus in the story: the focus
		// goes to the heading of "Meine Hörbücher" (prototype-spec §10.3).
		if (to?.route.id === '/app/mine' && takeMineFocus()) {
			viewHeading()?.focus({ preventScroll: true });
			return;
		}
		if (type !== 'popstate' || from?.route.id !== '/app/books/[asin]') return;
		const asin = from.params?.asin;
		if (!asin) return;
		void tick().then(() => focusBookInView(asin));
	});

	/** A view of the app with the frame: not a book's page, not the login. */
	function isView(route: string | null | undefined): boolean {
		return !!route?.startsWith('/app') && route !== '/app/books/[asin]' && route !== '/app/login';
	}

	// Opening a book's page from another view of the app: from 900px the view fades away over the
	// page that comes (`fadeOutView`), as the ground comes over it in the prototype. Leaving a
	// book's page for another view: from 900px the page sinks and fades out over the view that
	// comes (`fadeOutPage`); asked for on it, its cover flies to "Meine Hörbücher" first, on every
	// width. Both copies are made before the router changes the page, and what is under them takes
	// taps and the focus at once. Another book's page fades in as before.
	onNavigate(({ from, to, shallow }) => {
		// A sheet over the page changes nothing about the page.
		if (shallow) return;
		// From now on a book's page fades in where it opens (not when the document loads it).
		noteNavigation();
		if (to?.route.id === '/app/books/[asin]' && isView(from?.route.id) && desktop.current) {
			fadeOutView(document.querySelector('main'));
		}
		if (from?.route.id !== '/app/books/[asin]') return;
		const asin = from.params?.asin;
		if (!asin) return;
		const flies = takeTabFlight(asin);
		if (!isView(to?.route.id)) return;
		const bookPage = document.querySelector('[data-book-page]');
		if (flies) {
			void flyToTab(asin, bookPage?.querySelector('[data-big-cover]') ?? null).then(
				(landed) => landed && tips.land(asin)
			);
		}
		if (desktop.current) fadeOutPage(bookPage);
	});

	type Entry = {
		tab: Tab;
		route: '/app' | '/app/mine' | '/app/profile';
		label: MessageKey;
		icon: typeof Compass;
		/** `data-tour` name, the same in the side bar and in the bar at the bottom. */
		tour: string;
	};

	// Three tabs (prototype-spec §3): what to hear, the own audiobooks, the profile. Everything
	// else is in the profile: Nachrichten under its own heading, Merkliste, Kalender, Lücken,
	// Listen, Meldungen and the admin area in its "Mehr"; the search lives on Entdecken.
	const navigation: readonly Entry[] = [
		{
			tab: 'discover',
			route: '/app',
			label: 'app.nav.discover',
			icon: Compass,
			tour: 'nav-discover'
		},
		{
			tab: 'mine',
			route: '/app/mine',
			label: 'portal.mine.title',
			icon: LibraryBig,
			tour: 'nav-mine'
		},
		{
			tab: 'profile',
			route: '/app/profile',
			label: 'app.nav.profile',
			icon: UserRound,
			tour: 'nav-profile'
		}
	];

	/**
	 * The tab of this page. The page of a book opens from every tab: the tab it was opened from
	 * stays marked, as the view it lies over in the prototype.
	 */
	const here = $derived(tabOf(page.url.pathname));
	let lastTab = $state<Tab>('discover');
	$effect(() => {
		if (here !== null) lastTab = here;
	});
	const shownTab = $derived(here ?? lastTab);

	// Another tab: the thank-you cards of "Meine Hörbücher" go, and the next look there is a new
	// visit. The page of a book is no tab, so coming back from it keeps them.
	$effect(() => {
		if (here !== null && here !== 'mine') untrack(() => leaveMine());
	});

	/**
	 * `page` on the tab's own page; `true` on a page within it (a list in the profile, one
	 * request); none on the page of a book, which is not the tab's though the tab stays marked.
	 */
	function current(item: Entry): 'page' | 'true' | undefined {
		if (here !== item.tab) return undefined;
		return samePage(page.url.pathname, resolve(item.route)) ? 'page' : 'true';
	}

	/**
	 * A tap on the tab one is on: up to the top of it (gliding, or at once under reduced motion);
	 * on Entdecken the search closes too. From a page below the tab (a list in the profile) the
	 * link leads to the tab as any link.
	 */
	function again(event: MouseEvent, item: Entry): void {
		if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.shiftKey) return;
		if (!samePage(page.url.pathname, resolve(item.route))) return;
		event.preventDefault();
		const top = (): void => window.scrollTo({ top: 0, behavior: scrollBehavior() });
		// The search closes as Back would close it, then the page goes up.
		if (item.tab === 'discover' && page.url.searchParams.has('q')) void closeSearch().then(top);
		else top();
	}

	/**
	 * The side bar's foot, in the muted face of the prototype: "So funktioniert AudioARR" fits on
	 * one line, and a longer text would wrap at the left instead of spilling over.
	 */
	const sideFoot =
		'grid min-h-11 w-full grid-cols-[1.375rem_1fr] items-center gap-3 rounded-[9px] px-2.5 py-1.5 text-left text-sm leading-tight font-semibold text-fg-muted hover:bg-fg/4 hover:text-fg';
</script>

<svelte:document onclickcapture={strayClick} />
<!-- After the handlers of the view, before the router: a tap on a book can still become a sheet. -->
<svelte:body onclick={openBookLinks} />

{#if bare}
	{@render children()}
{:else}
	<!-- Inert while a book, the story or the introduction lies over it: views, side bar, tab bar. -->
	<div class="flex min-h-screen" inert={sheetAsin !== null || storyShown || introMode !== null}>
		<!-- From 900px the three tabs stand at the side, the help at its foot. -->
		<aside
			class="sticky top-0 hidden h-screen w-64 shrink-0 flex-col border-r border-border bg-surface px-3.5 pt-5.5 pb-4.5 desktop:flex"
		>
			<a href={resolve('/app')} class="mb-5.5 self-start px-2.5">
				<BrandMark />
			</a>

			<nav aria-label={t('portal.nav.label')} class="grid gap-1">
				{#each navigation as item (item.route)}
					{@const on = shownTab === item.tab}
					<a
						href={resolve(item.route)}
						onclick={(event) => again(event, item)}
						aria-current={current(item)}
						data-tour={item.tour}
						class={[
							'grid h-11 grid-cols-[1.375rem_1fr_auto] items-center gap-3 rounded-[9px] px-2.5 text-[0.9375rem] font-semibold whitespace-nowrap',
							on ? 'bg-surface-raised text-fg' : 'text-fg-faint hover:bg-fg/4 hover:text-fg'
						]}
					>
						<item.icon class="size-5.5" aria-hidden="true" data-tab-icon={item.tab} />
						<span class="truncate">{t(item.label)}</span>
						{#if item.tab === 'mine' && badge.count > 0}
							<span
								class="grid h-4.5 min-w-4.5 place-items-center rounded-[9px] bg-accent px-1.25 text-[0.6875rem] leading-none font-bold text-accent-fg tabular-nums"
							>
								{badge.count}<span class="sr-only">{` ${t('portal.nav.fresh')}`}</span>
							</span>
						{/if}
					</a>
				{/each}
			</nav>

			<div class="mt-auto">
				<!-- The same words as in the profile; the admin area keeps "Einführung". -->
				<button
					type="button"
					onclick={(event) => void openIntro('help', event.currentTarget)}
					class={sideFoot}
				>
					<GraduationCap class="size-5.5" aria-hidden="true" />
					{t('portal.profile.howItWorks')}
				</button>
			</div>
		</aside>

		<div class="flex min-w-0 flex-1 flex-col">
			<!--
				On phones it stays on top with the sign; from 900px only the own initial is left in it,
				and it scrolls away with the page, without a rule (prototype `.top`).
			-->
			<header
				class="sticky top-0 z-20 flex h-14 items-center gap-2.5 border-b border-border bg-surface px-4 desktop:static desktop:h-16 desktop:border-b-0 desktop:px-8 uw:frame-x"
			>
				<a href={resolve('/app')} class="desktop:hidden">
					<BrandMark />
				</a>

				<div class="ml-auto flex items-center gap-1.5">
					{#if user}
						<a
							href={resolve('/app/profile')}
							title={t('auth.signedInAs', { name: user.name })}
							class="grid size-11 place-items-center rounded-full desktop:size-9"
						>
							<span
								class="grid size-9 place-items-center rounded-full bg-avatar text-sm font-bold text-avatar-fg uppercase"
								aria-hidden="true">{user.name.slice(0, 1)}</span
							>
							<span class="sr-only">{t('auth.signedInAs', { name: user.name })}</span>
						</a>
					{/if}
				</div>
			</header>

			<main
				class={[
					'w-full flex-1 px-4 py-6 pb-24 desktop:px-8 desktop:pb-10',
					!bookPage && 'max-w-[76rem] uw:max-w-none uw:frame-x'
				]}
			>
				{@render children()}
			</main>
		</div>

		<!--
			On phones the three tabs sit at the bottom, within reach of the thumb, on the flat ground
			of the page (no blur). `data-tab-bar`: what scrolls into view stops above them
			(`scroll-padding-bottom` in routes/layout.css).
		-->
		<nav
			aria-label={t('portal.nav.label')}
			data-tab-bar
			class="fixed inset-x-0 bottom-0 z-20 grid grid-cols-3 border-t border-border bg-surface/94 pb-[env(safe-area-inset-bottom)] desktop:hidden"
		>
			{#each navigation as item (item.route)}
				{@const on = shownTab === item.tab}
				<a
					href={resolve(item.route)}
					onclick={(event) => again(event, item)}
					aria-current={current(item)}
					data-tour={item.tour}
					class={[
						'relative grid h-16 content-center justify-items-center gap-0.75 text-xs font-semibold focus-visible:rounded-button focus-visible:-outline-offset-4',
						on ? 'text-fg' : 'text-fg-faint hover:bg-fg/4 hover:text-fg'
					]}
				>
					{#if on}
						<span class="absolute inset-x-[30%] top-0 h-0.5 bg-accent" aria-hidden="true"></span>
					{/if}
					<!-- `data-tab-icon`: where a cover flies after "Anfragen" (`lib/book/fly.ts`). -->
					<item.icon class="size-5.5" aria-hidden="true" data-tab-icon={item.tab} />
					{t(item.label)}
					{#if item.tab === 'mine' && badge.count > 0}
						<span
							class="absolute top-1.75 left-[calc(50%+6px)] grid h-4.5 min-w-4.5 place-items-center rounded-[9px] bg-accent px-1.25 text-[0.6875rem] leading-none font-bold text-accent-fg tabular-nums"
						>
							{badge.count}<span class="sr-only">{` ${t('portal.nav.fresh')}`}</span>
						</span>
					{/if}
				</a>
			{/each}
		</nav>
	</div>

	<!-- The cart of the bookshelf stays in reach on every view; a book's sheet lies over it. -->
	{#if look.current === 'shelf' && user && sheetAsin === null && !storyShown && introMode === null}
		<Cart />
	{/if}

	{#if sheetAsin}
		<BookSheet asin={sheetAsin} onclose={close} />
	{/if}

	{#if storyShown && storyKey}
		<Story at={storyKey} onclose={endStory} ontomine={storyMine} />
	{/if}

	{#if introMode}
		<Intro mode={introMode} {user} onclose={endIntro} />
	{/if}

	<Tip {user} layered={sheetAsin !== null || storyShown || introMode !== null || bookPage} />

	<!--
		The toast lies over everything, outside the frame: whatever turns inert while a book or the
		story lies over the view, "Rückgängig" stays in reach.
	-->
	<Toast />
{/if}
