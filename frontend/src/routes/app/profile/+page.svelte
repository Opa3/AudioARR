<script lang="ts">
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { adminAreaUrl, can, logout, usesAdminArea } from '#lib/api/auth.ts';
	import type { Language } from '#lib/api/catalog.ts';
	import { bookLanguages, pairChoices, pairLabels, pairOf } from '#lib/app/languages.ts';
	import { OwnLanguages } from '#lib/app/own-languages.svelte.ts';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import PaletteChoice from '#lib/components/PaletteChoice.svelte';
	import { i18n, localeNames, locales, t } from '#lib/i18n/index.svelte.ts';
	import Choice from '#lib/portal/Choice.svelte';
	import PushSwitch from '#lib/portal/PushSwitch.svelte';
	import { quotaSentence } from '#lib/portal/quota.ts';
	import { appThemes, look, looks, palette, theme } from '#lib/theme.svelte.ts';
	import { openIntro } from '#lib/tour/intro.svelte.ts';
	import { ChevronRight } from '@lucide/svelte';
	import { onMount } from 'svelte';

	/*
	 * Own account in the request app, slim as the portal prototype (docs/portal.md): the name, how
	 * many audiobooks the limits still leave (the server's quota), the audiobook languages, the
	 * look, messages, help, and a quiet list of the rest.
	 */
	const user = $derived(page.data.auth?.user ?? null);
	const requests = $derived(can(user, 'request'));
	const adminLink = $derived(
		usesAdminArea(user) ? adminAreaUrl(page.data.auth, page.url.origin) : null
	);

	// The same setting as on the first card of the introduction.
	const own = new OwnLanguages();
	const me = $derived(own.me);

	onMount(() => {
		void own.load();
	});

	const name = $derived(me?.display_name || user?.name || t('app.profile.title'));
	const quota = $derived(requests && me ? quotaSentence(me.quota, t, i18n.locale) : null);

	function languageName(language: Language): string {
		return t(language === 'en' ? 'settings.language.en' : 'settings.language.de');
	}

	async function signOut(): Promise<void> {
		const atProvider = await logout('/app/login').catch(() => null);
		if (atProvider) {
			// Keycloak logs out as well and sends the browser back to the login page.
			window.location.assign(atProvider);
			return;
		}
		await goto(resolve('/app/login'), { invalidateAll: true });
	}

	// The prototype's section titles: 30px above and 12px below, 40px and 14px on wide screens.
	const heading = 'mb-3 title-section desktop:mb-3.5';
	const entry =
		'flex min-h-button-sm w-full items-center justify-between gap-3 px-4 text-left text-fg-muted hover:text-fg';
</script>

<svelte:head>
	<title>{t('app.profile.title')} · AudioARR</title>
</svelte:head>

<div class="max-w-[40rem] pb-8 uw:max-w-none" data-tour="profile" data-page="narrow">
	<PageHeader title={name} note={quota ?? undefined} />
	{#if own.loadProblem}
		<p class="mb-6 text-sm text-danger" role="alert">{t('error.network')}</p>
	{/if}

	<div class="grid gap-7.5 pt-1.5 desktop:gap-10 desktop:pt-4">
		<section aria-labelledby="profile-languages">
			<h2 id="profile-languages" class={heading}>
				{t(requests ? 'portal.profile.languages' : 'portal.profile.language')}
			</h2>
			{#if requests}
				<Choice
					labelledby="profile-languages"
					value={me ? pairOf(me) : null}
					options={pairChoices(me).map((pair) => ({ value: pair, label: t(pairLabels[pair]) }))}
					disabled={me === null}
					stack
					onchange={(pair) => void own.choosePair(pair)}
				/>
			{:else}
				<Choice
					labelledby="profile-languages"
					value={me?.default_language ?? null}
					options={bookLanguages.map((language) => ({
						value: language,
						label: languageName(language)
					}))}
					disabled={me === null}
					onchange={(language) => void own.chooseLanguage(language)}
				/>
			{/if}
			<!-- Takes room only while it says something, and is read out when it does. -->
			<p class="text-sm" aria-live="polite">
				{#if own.saving === 'problem'}
					<span class="mt-2 block text-danger">{t('tour.setup.problem')}</span>
				{:else if own.saving === 'saved'}
					<span class="mt-2 block text-fg-muted">{t('app.profile.saved')}</span>
				{/if}
			</p>
		</section>

		<section aria-labelledby="profile-look">
			<h2 id="profile-look" class={heading}>{t('portal.profile.look')}</h2>
			<p id="profile-view" class="mb-2 text-sm font-semibold text-fg-muted">
				{t('shelf.profile.view')}
			</p>
			<Choice
				labelledby="profile-view"
				value={look.current}
				options={looks.map((choice) => ({ value: choice, label: t(`shelf.profile.${choice}`) }))}
				onchange={(choice) => (look.current = choice)}
			/>
			{#if look.current === 'shelf'}
				<!-- The bookshelf brings its own colours: theme and colour theme belong to the classic look. -->
				<p class="mt-2 text-sm text-fg-muted">{t('shelf.profile.hint')}</p>
			{/if}
			<p id="profile-theme" class="mt-4 mb-2 text-sm font-semibold text-fg-muted">
				{t('shelf.profile.colours')}
			</p>
			<Choice
				labelledby="profile-theme"
				value={theme.current}
				options={appThemes.map((choice) => ({ value: choice, label: t(`portal.theme.${choice}`) }))}
				onchange={(choice) => (theme.current = choice)}
			/>
			<p id="profile-palette" class="mt-4 mb-2 text-sm font-semibold text-fg-muted">
				{t('palette.label')}
			</p>
			<PaletteChoice
				labelledby="profile-palette"
				value={palette.current}
				onchange={(choice) => (palette.current = choice)}
			/>
			<div
				class="mt-3 flex flex-wrap items-center gap-x-1 text-sm text-fg-muted"
				role="group"
				aria-labelledby="profile-app-language"
			>
				<span id="profile-app-language" class="mr-1">{t('portal.profile.appLanguage')}</span>
				{#each locales as locale (locale)}
					<button
						type="button"
						aria-pressed={i18n.locale === locale}
						onclick={() => (i18n.locale = locale)}
						class="min-h-button-sm rounded-[0.5rem] px-2 hover:text-fg aria-pressed:font-semibold aria-pressed:text-fg"
					>
						{localeNames[locale]}
					</button>
				{/each}
			</div>
		</section>

		<section aria-labelledby="profile-news">
			<h2 id="profile-news" class={heading}>{t('portal.profile.news')}</h2>
			<p class="text-fg-muted">{t('portal.profile.newsText')}</p>
			<div class="mt-3 grid gap-2"><PushSwitch /></div>
			<a href={resolve('/app/profile/notifications')} class="mt-3 inline-block text-sm link">
				{t('portal.profile.newsSettings')}
			</a>
		</section>

		<section aria-labelledby="profile-help">
			<h2 id="profile-help" class={heading}>{t('portal.profile.help')}</h2>
			<button
				type="button"
				onclick={(event) => void openIntro('help', event.currentTarget)}
				data-tour="tour-restart"
				class="flex h-button w-full items-center justify-center gap-2 rounded-button border border-fg/30 px-4.5 font-semibold text-fg hover:bg-surface-hover"
			>
				{t('portal.profile.howItWorks')}
			</button>
		</section>

		<nav aria-labelledby="profile-more">
			<h2 id="profile-more" class={heading}>{t('portal.profile.more')}</h2>
			<!-- The message settings are linked once, under "Nachrichten" above. -->
			<ul class="divide-y divide-border rounded-panel border border-border">
				{#if requests}
					<li>
						<a href={resolve('/app/watchlist')} class={entry}>
							{t('watchlist.title')}
							<ChevronRight class="size-4 shrink-0" aria-hidden="true" />
						</a>
					</li>
				{/if}
				{#if can(user, 'report_issues')}
					<li>
						<a href={resolve('/app/reports')} class={entry}>
							{t('reports.ownTitle')}
							<ChevronRight class="size-4 shrink-0" aria-hidden="true" />
						</a>
					</li>
				{/if}
				{#if can(user, 'request_advanced')}
					<li>
						<a href={resolve('/app/profile/lists')} class={entry}>
							{t('lists.ownTitle')}
							<ChevronRight class="size-4 shrink-0" aria-hidden="true" />
						</a>
					</li>
				{/if}
				<li>
					<a href={resolve('/app/calendar')} class={entry}>
						{t('app.nav.calendar')}
						<ChevronRight class="size-4 shrink-0" aria-hidden="true" />
					</a>
				</li>
				<li>
					<a href={resolve('/app/gaps')} class={entry}>
						{t('app.nav.gaps')}
						<ChevronRight class="size-4 shrink-0" aria-hidden="true" />
					</a>
				</li>
				{#if adminLink}
					<li>
						<!-- eslint-disable svelte/no-navigation-without-resolve -- '/' or another address -->
						<a href={adminLink} data-sveltekit-reload class={entry}>
							{t('app.adminArea')}
							<ChevronRight class="size-4 shrink-0" aria-hidden="true" />
						</a>
						<!-- eslint-enable svelte/no-navigation-without-resolve -->
					</li>
				{/if}
				<li>
					<button type="button" onclick={signOut} class={entry}>{t('auth.logout')}</button>
				</li>
			</ul>
		</nav>
	</div>
</div>
