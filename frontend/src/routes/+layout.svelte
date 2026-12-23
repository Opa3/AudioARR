<script lang="ts">
	import '@fontsource-variable/hanken-grotesk/wght.css';
	import '@fontsource-variable/newsreader/opsz.css';
	import './layout.css';
	import favicon from '#lib/assets/favicon.svg';
	import { goto, invalidateAll } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import AccountMenu from '#lib/admin/AccountMenu.svelte';
	import JumpBox from '#lib/admin/JumpBox.svelte';
	import { navGroups, tourName, visible, type AdminRoute } from '#lib/admin/pages.ts';
	import {
		health,
		openReports,
		refreshHealth,
		refreshOpenReports
	} from '#lib/admin/state.svelte.ts';
	import { loadAccount } from '#lib/account/account.svelte.ts';
	import { adminAreaAllows, appAllows, appUrl, can, isAdmin, logout } from '#lib/api/auth.ts';
	import { setUnauthorizedHandler } from '#lib/api/client.ts';
	import BrandMark from '#lib/components/BrandMark.svelte';
	import { loadDashboardSwitch } from '#lib/dashboard/switch.svelte.ts';
	import { loadEbooksSwitch } from '#lib/ebooks/switch.svelte.ts';
	import { loadUpdateHint, updateHint } from '#lib/updates/hint.svelte.ts';
	import { reloadOnLive } from '#lib/live.ts';
	import { reportEvents } from '#lib/reports/labels.ts';
	import { toneDot, type Tone } from '#lib/wishes/labels.ts';
	import { refreshWaiting, waiting } from '#lib/wishes/waiting.svelte.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { samePage, startPage } from '#lib/tour/steps.ts';
	import Tour from '#lib/tour/Tour.svelte';
	import { tour } from '#lib/tour/tour.svelte.ts';
	import { theme } from '#lib/theme.svelte.ts';
	import { CircleArrowUp, Compass } from '@lucide/svelte';
	import { untrack } from 'svelte';
	import type { LayoutProps } from './$types';

	let { children, data }: LayoutProps = $props();

	// The request app and the admin area have their own default theme (docs/oberflaeche.md).
	$effect(() => theme.enter(page.url.pathname));

	// The login page has no navigation around it; the request app under /app brings its own
	// frame (docs/portal.md).
	const bare = $derived(page.url.pathname === resolve('/login') || appAllows(page.url.pathname));
	const user = $derived(data.auth?.user ?? null);

	// What the person chose (look, language of the app) and saw of the introduction lives at their
	// account and follows them to every browser: read once per login, here, for both areas.
	$effect(() => {
		const who = user;
		untrack(() => void loadAccount(who));
	});

	// A 401 anywhere means the session has ended: loading again sends the user to the login.
	setUnauthorizedHandler(() => void invalidateAll());

	async function signOut(): Promise<void> {
		const atProvider = await logout('/login').catch(() => null);
		if (atProvider) {
			// Keycloak logs out as well and sends the browser back to the login page.
			window.location.assign(atProvider);
			return;
		}
		await goto(resolve('/login'), { invalidateAll: true });
	}

	// The admin area. Users of the request app never see it (see +layout.ts); approvers and
	// other roles without admin rights see only their entries (AP-180), in the same groups.
	const groups = $derived(visible(navGroups, (route) => adminAreaAllows(user, route)));
	// What users see, under its own address if it has one.
	const requestApp = $derived(appUrl(data.auth));
	const admin = $derived(!bare && user !== null && isAdmin(user));

	// Whether the page "Gesamtübersicht" is switched on decides if it is in the navigation. Only
	// admins can read the setting; for anybody else the entry stays out.
	$effect(() => {
		const who = admin ? user : null;
		untrack(() => void loadDashboardSwitch(who));
	});

	// The same for the page of the e-book requests, which approvers see too.
	$effect(() => {
		const who = !bare && user && adminAreaAllows(user, '/ebooks') ? user : null;
		untrack(() => void loadEbooksSwitch(who));
	});

	// Whether a newer release exists decides if the top bar shows the hint. Only admins can read
	// it; it is asked once per login (the server keeps the answer for hours).
	$effect(() => {
		const who = admin ? user : null;
		untrack(() => void loadUpdateHint(who));
	});
	const newerRelease = $derived(
		admin && updateHint.info?.update_available ? updateHint.info.latest : null
	);

	// Wishes that wait for approval, next to "Wishes" for those who approve (AP-181).
	const approves = $derived(!bare && can(user, 'manage_requests'));
	$effect(() => {
		if (!approves) return;
		void refreshWaiting();
		return reloadOnLive(() => void refreshWaiting(), { kinds: ['wish.'] });
	});

	// Open reports, next to "Meldungen" for those who answer them.
	const answers = $derived(!bare && can(user, 'manage_issues'));
	$effect(() => {
		if (!answers) return;
		void refreshOpenReports();
		return reloadOnLive(() => void refreshOpenReports(), { kinds: reportEvents });
	});

	// The state of the installation in the top bar, the same checks as on the system page.
	$effect(() => {
		if (!admin) return;
		void refreshHealth();
		return reloadOnLive(() => void refreshHealth(), {
			kinds: ['system.', 'job.failed', 'import.', 'download.', 'download_client.', 'service.']
		});
	});
	const healthState = $derived.by<{ tone: Tone; label: string } | null>(() => {
		const report = health.report;
		if (!report) return health.failed ? { tone: 'muted', label: t('admin.health.unknown') } : null;
		const count = report.checks.filter(
			(check) => check.status === 'warning' || check.status === 'error'
		).length;
		if (report.status === 'error') {
			return { tone: 'danger', label: t('admin.health.error', { count }) };
		}
		if (report.status === 'warning') {
			return { tone: 'warn', label: t('admin.health.warning', { count }) };
		}
		return { tone: 'ok', label: t('admin.health.ok') };
	});

	/** The number next to an entry: what waits there for a person. */
	function countFor(route: AdminRoute): { count: number; label: string } | null {
		if (route === '/wishes' && approves && waiting.count > 0) {
			const { count, answered } = waiting;
			return {
				count,
				label: answered
					? t('nav.waitingAnswered', { count, answered })
					: t('nav.waiting', { count })
			};
		}
		if (route === '/reports' && answers && openReports.count > 0) {
			return {
				count: openReports.count,
				label: t('nav.openReports', { count: openReports.count })
			};
		}
		return null;
	}

	function isActive(route: AdminRoute): boolean {
		const path = page.url.pathname;
		const base = resolve(route);
		if (route === '/') return samePage(path, base);
		return samePage(path, base) || path.startsWith(`${base}/`);
	}

	// Narrow screens: the row of entries scrolls sideways, and the entry of the page shown
	// stays in view.
	let strip = $state<HTMLElement | null>(null);
	$effect(() => {
		void page.url.pathname;
		const active = strip?.querySelector<HTMLElement>('[aria-current="page"]');
		if (!strip || !active) return;
		strip.scrollLeft = active.offsetLeft - (strip.clientWidth - active.offsetWidth) / 2;
	});

	const sideEntry =
		'flex h-9 items-center gap-[0.6875rem] rounded-md px-2.5 text-sm font-semibold text-fg-muted hover:bg-surface-hover hover:text-fg';
	const countBadge =
		'grid h-5 min-w-5 place-items-center rounded-full bg-fg px-1.5 text-xs font-bold text-surface tabular-nums';

	$effect(() => {
		document.documentElement.lang = i18n.locale;
	});

	// The introduction to the admin area offers itself once, where the login leads to
	// (docs/einfuehrung.md). The request app offers its own in its layout.
	$effect(() => {
		if (bare || !user) return;
		if (samePage(page.url.pathname, resolve(startPage(user)))) {
			tour.offer('admin', user);
		}
	});
</script>

<svelte:head>
	<title>{t('app.name')}</title>
	<link rel="icon" href={favicon} />
</svelte:head>

{#if bare}
	{@render children()}
{:else}
	<div class="flex min-h-screen">
		<!-- Wide screens: the navigation stands at the side, in groups. -->
		<aside
			class="sticky top-0 hidden h-screen w-58 shrink-0 flex-col border-r border-border bg-surface-sunken px-3 pt-5 pb-3 lg:flex"
		>
			<a href={resolve(startPage(user))} class="mb-4 flex items-center px-2.5">
				<BrandMark />
				<span
					class="ml-auto rounded border border-border-strong px-1.5 text-[0.71875rem] leading-[1.0625rem] font-bold tracking-wide text-fg-muted"
				>
					{t('admin.tag')}
				</span>
			</a>

			<nav
				aria-label={t('nav.label')}
				data-tour="nav"
				class="-mx-1 grid gap-0.5 overflow-y-auto px-1"
			>
				{#each groups as group (group.label)}
					{#if group.label}
						<div class="px-2.5 pt-4 pb-1 text-xs font-semibold tracking-wide text-fg-faint">
							{t(group.label)}
						</div>
					{/if}
					{#each group.entries as item (item.route)}
						{@const active = isActive(item.route)}
						{@const count = countFor(item.route)}
						<a
							href={resolve(item.route)}
							aria-current={active ? 'page' : undefined}
							data-tour={tourName(item.label)}
							class={[sideEntry, active && 'bg-surface-hover text-fg']}
						>
							<item.icon class="size-[1.125rem] shrink-0" aria-hidden="true" />
							{t(item.label)}
							{#if count}
								<span class={['ml-auto', countBadge]} title={count.label}>
									<span aria-hidden="true">{count.count}</span>
									<span class="sr-only">{count.label}</span>
								</span>
							{/if}
						</a>
					{/each}
				{/each}
			</nav>

			<div class="mt-auto grid gap-0.5 pt-4">
				<!-- eslint-disable svelte/no-navigation-without-resolve -- /app or its own address -->
				<a href={requestApp} data-sveltekit-reload data-tour="nav-request-app" class={sideEntry}>
					<Compass class="size-[1.125rem] shrink-0" aria-hidden="true" />
					{t('nav.requestApp')}
				</a>
				<!-- eslint-enable svelte/no-navigation-without-resolve -->
				{#if user}
					<div class="mt-2 border-t border-border pt-2">
						<AccountMenu {user} onsignout={signOut} ontour={() => tour.start('admin', user)} />
					</div>
				{/if}
			</div>
		</aside>

		<div class="flex min-w-0 flex-1 flex-col">
			<header
				class="sticky top-0 z-20 flex h-14 items-center gap-1.5 border-b border-border bg-surface px-4 lg:h-16 lg:gap-4 lg:px-8 uw:frame-x"
			>
				<a href={resolve(startPage(user))} class="mr-auto lg:hidden">
					<BrandMark />
				</a>
				<JumpBox {user} appHref={requestApp} />
				<div class="flex items-center gap-1.5 lg:ml-auto">
					{#if newerRelease}
						<a
							href={resolve('/system')}
							title={t('updates.nav.title', { version: newerRelease.version })}
							class="flex h-11 items-center gap-2 rounded-md px-2 text-[0.84375rem] font-semibold text-fg-muted hover:text-fg lg:h-9.5"
						>
							<CircleArrowUp class="size-4 shrink-0 text-accent" aria-hidden="true" />
							<span class="sr-only sm:not-sr-only">
								{t('updates.nav', { version: newerRelease.version })}
							</span>
						</a>
					{/if}
					{#if admin && healthState}
						<a
							href={resolve('/system')}
							title={healthState.label}
							class="flex h-11 items-center gap-2 rounded-md px-2 text-[0.84375rem] font-semibold text-fg-muted hover:text-fg lg:h-9.5"
						>
							<span
								class={['size-2 shrink-0 rounded-full', toneDot[healthState.tone]]}
								aria-hidden="true"
							></span>
							<span class="sr-only lg:not-sr-only">{healthState.label}</span>
						</a>
					{/if}
					{#if user}
						<div class="lg:hidden">
							<AccountMenu
								{user}
								compact
								onsignout={signOut}
								ontour={() => tour.start('admin', user)}
							/>
						</div>
					{/if}
				</div>
			</header>

			<!-- Narrow screens: the entries in one row that scrolls sideways, without the headings. -->
			<nav
				bind:this={strip}
				aria-label={t('nav.label')}
				data-tour="nav"
				class="relative flex gap-1 overflow-x-auto border-b border-border bg-surface-sunken px-2 py-1.5 lg:hidden"
			>
				{#each groups as group (group.label)}
					{#each group.entries as item (item.route)}
						{@const active = isActive(item.route)}
						{@const count = countFor(item.route)}
						<a
							href={resolve(item.route)}
							aria-current={active ? 'page' : undefined}
							data-tour={tourName(item.label)}
							class={[
								'relative flex h-9 shrink-0 items-center gap-2 rounded-md px-2.5 text-sm font-semibold whitespace-nowrap',
								active ? 'bg-surface-hover text-fg' : 'text-fg-muted'
							]}
						>
							<item.icon class="size-[1.0625rem] shrink-0" aria-hidden="true" />
							{t(item.label)}
							{#if count}
								<span class={countBadge}>
									<span aria-hidden="true">{count.count}</span>
									<span class="sr-only">{count.label}</span>
								</span>
							{/if}
						</a>
					{/each}
				{/each}
				<!-- eslint-disable svelte/no-navigation-without-resolve -- /app or its own address -->
				<a
					href={requestApp}
					data-sveltekit-reload
					data-tour="nav-request-app"
					class="relative flex h-9 shrink-0 items-center gap-2 rounded-md px-2.5 text-sm font-semibold whitespace-nowrap text-fg-muted"
				>
					<Compass class="size-[1.0625rem] shrink-0" aria-hidden="true" />
					{t('nav.requestApp')}
				</a>
				<!-- eslint-enable svelte/no-navigation-without-resolve -->
			</nav>

			<main class="min-w-0 flex-1 px-4 py-6 lg:px-8 lg:py-7 uw:frame-x">
				{@render children()}
			</main>
		</div>
	</div>
{/if}

<Tour />
