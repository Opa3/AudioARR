<script lang="ts">
	import { can, type UserInfo } from '#lib/api/auth.ts';
	import type { Language } from '#lib/api/catalog.ts';
	import { bookLanguages, pairChoices, pairLabels, pairOf } from '#lib/app/languages.ts';
	import { me as myself } from '#lib/app/me.svelte.ts';
	import { OwnLanguages } from '#lib/app/own-languages.svelte.ts';
	import BrandMark from '#lib/components/BrandMark.svelte';
	import { i18n, localeNames, locales, t, type MessageKey } from '#lib/i18n/index.svelte.ts';
	import { transitionOf } from '#lib/motion.ts';
	import Choice from '#lib/portal/Choice.svelte';
	import { appThemes, theme } from '#lib/theme.svelte.ts';
	import { X } from '@lucide/svelte';
	import { onMount, tick } from 'svelte';
	import type { TransitionConfig } from 'svelte/transition';
	import { FAN, PAGE_COVERS, type IntroMode } from './intro.svelte.ts';

	/**
	 * The introduction of the request app (prototype-spec §11, docs/einfuehrung.md). On the first
	 * visit two cards: setting up (the look and the audiobook languages, the same settings as in
	 * the profile, kept at once), then the four steps from asking to listening. As help ("So
	 * funktioniert AudioARR") the four steps alone, with an X and "Fertig". Someone who may not
	 * request gets the first card only: the steps are about requests.
	 *
	 * On phones it takes the whole screen; from 900px it is a card over the darkened page, and in
	 * help a tap beside it closes it. A dialog without `showModal()`, as the story: the frame that
	 * hosts it (`onclose`, the history entry `page.state.intro`) makes the rest inert. Esc closes
	 * it, and on the first visit the defaults stay.
	 */
	let { mode, user, onclose }: { mode: IntroMode; user: UserInfo | null; onclose: () => void } =
		$props();

	// The mode is fixed while it is open: another one is another entry in the history.
	// svelte-ignore state_referenced_locally
	const help = mode === 'help';
	const requests = $derived(can(user, 'request'));
	/** The cards shown: help is the steps alone; without requests there are no steps. */
	const pages = $derived<readonly ('setup' | 'steps')[]>(
		help ? ['steps'] : requests ? ['setup', 'steps'] : ['setup']
	);

	let at = $state(0);
	const current = $derived(pages[Math.min(at, pages.length - 1)]);
	const last = $derived(at >= pages.length - 1);
	/** The first card shows without rising; a change of card rises (`introRise`). */
	let moved = $state(false);

	const own = new OwnLanguages();
	onMount(() => {
		if (!help) void own.load();
	});

	/**
	 * Three covers of the page behind, fanned out above the welcome (decoration): the first ones of
	 * Entdecken's rows. None when the page shows none; a picture that does not load is left out.
	 */
	const picked: string[] = [];
	if (!help && typeof document !== 'undefined') {
		for (const image of document.querySelectorAll<HTMLImageElement>(PAGE_COVERS)) {
			if (image.complete && image.naturalWidth === 0) continue;
			const source = image.currentSrc || image.src;
			if (source && !picked.includes(source)) picked.push(source);
			if (picked.length === FAN) break;
		}
	}
	let broken = $state<string[]>([]);
	const covers = $derived(picked.filter((cover) => !broken.includes(cover)));
	/** Where each cover lies in the fan: one in the middle, two to the sides, three in all. */
	const slots = $derived(covers.length === 1 ? [1] : covers.length === 2 ? [0, 2] : [0, 1, 2]);
	/** After "Zurück" the covers fan out again from a stack (`introFan`). */
	let fanned = $state(true);

	let root = $state<HTMLElement | null>(null);
	const headingId = $props.id();

	const steps = $derived<{ title: MessageKey; text: MessageKey }[]>([
		{ title: 'portal.step.ask', text: 'intro.steps.ask' },
		{
			title: 'portal.step.approve',
			// The same words as step 2 on every book, where it waits for nobody.
			text:
				myself.current?.requires_approval === false
					? 'portal.journey.noApproval'
					: 'portal.journey.approve'
		},
		{ title: 'portal.step.fetch', text: 'intro.steps.fetch' },
		{ title: 'portal.step.listen', text: 'intro.steps.listen' }
	]);

	function languageName(language: Language): string {
		return t(language === 'en' ? 'settings.language.en' : 'settings.language.de');
	}

	/** The heading of the card shown takes the focus, without scrolling. */
	async function focusHeading(): Promise<void> {
		await tick();
		root?.querySelector<HTMLElement>(`#${CSS.escape(headingId)}`)?.focus({ preventScroll: true });
	}

	onMount(() => {
		void focusHeading();
	});

	async function go(to: number): Promise<void> {
		if (to === at || to < 0 || to >= pages.length) return;
		moved = true;
		const back = to < at;
		at = to;
		root?.querySelector('[data-intro-scroll]')?.scrollTo({ top: 0 });
		if (back && pages[to] === 'setup') {
			fanned = false;
			// Two frames: the stack is drawn once before the covers move apart.
			requestAnimationFrame(() => requestAnimationFrame(() => (fanned = true)));
		}
		await focusHeading();
	}

	/** "Weiter", "Los geht’s", "Fertig". The second click of a double click does nothing. */
	function forward(event: MouseEvent): void {
		if (event.detail > 1) return;
		if (last) onclose();
		else void go(at + 1);
	}

	function back(event: MouseEvent): void {
		if (event.detail > 1) return;
		void go(at - 1);
	}

	function keydown(event: KeyboardEvent): void {
		if (event.key !== 'Escape' || event.defaultPrevented) return;
		event.preventDefault();
		event.stopPropagation();
		onclose();
	}

	/** The card that comes rises into place, as in the story. */
	function rise(_node: Element, { on }: { on: boolean }): TransitionConfig {
		if (!on) return { duration: 0 };
		return {
			...transitionOf('introRise'),
			css: (progress) =>
				`opacity: ${progress}; transform: translateY(${(1 - progress) * 12}px) scale(${0.97 + 0.03 * progress});`
		};
	}

	const cta =
		'inline-flex h-button shrink-0 items-center justify-center rounded-button bg-accent px-7 text-[1.0625rem] font-bold text-accent-fg transition-transform duration-(--motion-press) ease-(--motion-ease-answer) hover:bg-[color-mix(in_srgb,var(--accent)_88%,var(--accent-fg))] active:scale-[.97]';
	const ghost =
		'inline-flex h-button items-center justify-center rounded-button border border-fg/30 px-4.5 font-semibold text-fg hover:border-fg/60';
	const caption = 'text-[0.8125rem] font-semibold text-fg-muted';
</script>

<svelte:window onkeydowncapture={keydown} />

<div
	bind:this={root}
	role="dialog"
	aria-modal="true"
	aria-labelledby={headingId}
	data-intro-layer={mode}
	class="fixed inset-0 z-30 bg-surface desktop:bg-[rgb(0_0_0/0.7)]"
>
	<!-- From 900px the darkened page around the card; in help a tap on it closes. -->
	<div
		aria-hidden="true"
		class="absolute inset-0 max-desktop:hidden"
		onclick={help ? onclose : undefined}
	></div>
	<div
		data-intro-scroll
		class="absolute inset-0 flex flex-col overflow-y-auto bg-surface px-5 pt-3.5 pb-6 desktop:inset-auto desktop:top-1/2 desktop:left-1/2 desktop:max-h-[calc(100%-88px)] desktop:min-h-[min(560px,calc(100%-88px))] desktop:w-140 desktop:-translate-1/2 desktop:rounded-[1.25rem] desktop:border desktop:border-border desktop:px-9 desktop:py-7"
	>
		{#if help}
			<button
				type="button"
				onclick={onclose}
				aria-label={t('intro.close')}
				title={t('intro.close')}
				class="absolute top-2.5 right-2.5 z-1 grid size-11 place-items-center rounded-full text-fg hover:bg-fg/6"
			>
				<X class="size-5.5" strokeWidth={2.4} aria-hidden="true" />
			</button>
		{/if}
		<!-- The sign at the top, on phones only (the prototype's `.top`). -->
		<div class="flex h-11 shrink-0 items-center desktop:hidden">
			<BrandMark />
		</div>

		{#key current}
			<div
				in:rise={{ on: moved }}
				class="flex flex-[1_0_auto] flex-col justify-center gap-5.5 py-4 desktop:py-0"
				data-intro-page={current}
			>
				{#if current === 'setup'}
					{#if covers.length > 0}
						<div class="relative mb-1.5 h-37.5 desktop:h-42.5" aria-hidden="true">
							{#each covers as cover, index (cover)}
								<img
									src={cover}
									alt=""
									referrerpolicy="no-referrer"
									onerror={() => (broken = [...broken, cover])}
									class={[
										'fan absolute top-2.5 left-1/2 size-30.5 rounded-lg object-cover outline-1 outline-white/14 desktop:size-35',
										slots[index] === 1 && 'z-1',
										fanned && `fan-${slots[index]}`
									]}
								/>
							{/each}
						</div>
					{/if}
					<h2 id={headingId} tabindex="-1" class="title-intro outline-none">
						{t('intro.welcome.title')}
					</h2>
					<p class="-mt-2.5 text-base text-fg-muted">{t('intro.welcome.text')}</p>
					<div class="grid gap-4">
						<div class="grid gap-1.5">
							<span id={`${headingId}-look`} class={caption}>{t('intro.welcome.look')}</span>
							<Choice
								labelledby={`${headingId}-look`}
								value={theme.current}
								options={appThemes.map((choice) => ({
									value: choice,
									label: t(`portal.theme.${choice}`)
								}))}
								onchange={(choice) => (theme.current = choice)}
							/>
						</div>
						<div class="grid gap-1.5">
							<span id={`${headingId}-languages`} class={caption}>
								{t('intro.welcome.languages')}
							</span>
							{#if requests}
								<Choice
									labelledby={`${headingId}-languages`}
									value={own.me ? pairOf(own.me) : null}
									options={pairChoices(own.me).map((pair) => ({
										value: pair,
										label: t(pairLabels[pair])
									}))}
									disabled={own.me === null}
									onchange={(pair) => void own.choosePair(pair)}
								/>
							{:else}
								<Choice
									labelledby={`${headingId}-languages`}
									value={own.me?.default_language ?? null}
									options={bookLanguages.map((language) => ({
										value: language,
										label: languageName(language)
									}))}
									disabled={own.me === null}
									onchange={(language) => void own.chooseLanguage(language)}
								/>
							{/if}
							<p class="text-sm" aria-live="polite">
								{#if own.saving === 'problem' || own.loadProblem}
									<span class="mt-1 block text-danger">{t('tour.setup.problem')}</span>
								{/if}
							</p>
						</div>
						<!-- The language of the app, quiet as in the profile; it follows the browser. -->
						<div
							class="-mt-1 flex flex-wrap items-center gap-x-1 text-sm text-fg-muted"
							role="group"
							aria-labelledby={`${headingId}-app`}
						>
							<span id={`${headingId}-app`} class="mr-1">{t('portal.profile.appLanguage')}</span>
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
					</div>
				{:else}
					<h2 id={headingId} tabindex="-1" class="title-intro outline-none">
						{t('intro.steps.title')}
					</h2>
					<ol class="grid gap-5.5">
						{#each steps as step, index (step.title)}
							<li class="grid grid-cols-[1.875rem_1fr] gap-3.5">
								<span
									class="box-border grid size-7.5 place-items-center rounded-full border-[1.5px] border-fg-faint text-sm leading-none font-semibold text-fg"
									aria-hidden="true">{index + 1}</span
								>
								<span>
									<b class="block text-lg leading-tight font-semibold">{t(step.title)}</b>
									<span class="mt-0.5 block text-fg-muted">{t(step.text)}</span>
								</span>
							</li>
						{/each}
					</ol>
				{/if}
			</div>
		{/key}

		<div class="flex shrink-0 items-center justify-between gap-4">
			{#if pages.length > 1}
				<span class="flex gap-1.5" aria-hidden="true">
					{#each pages as page, index (page)}
						<i
							class={[
								'block h-1.5 rounded-[3px] transition-[width,background-color] duration-(--motion-intro-dots) ease-(--motion-ease-standard)',
								index === at ? 'w-4.5 bg-fg' : 'w-1.5 bg-border'
							]}
						></i>
					{/each}
				</span>
			{/if}
			<span class="ml-auto flex gap-2.5">
				{#if at > 0}
					<button type="button" onclick={back} class={ghost}>{t('intro.back')}</button>
				{/if}
				<button type="button" onclick={forward} class={cta}>
					{t(help ? 'intro.done' : last ? 'intro.start' : 'intro.next')}
				</button>
			</span>
		</div>
	</div>
</div>

<style>
	/* The three covers fanned out (prototype `.fan`): stacked, they move apart after "Zurück". */
	.fan {
		margin-left: -3.8125rem;
		transition: transform var(--motion-intro-fan) var(--motion-ease-answer);
	}

	.fan-0 {
		transform: translateX(-74px) rotate(-9deg);
	}

	.fan-1 {
		transform: translateY(-6px);
	}

	.fan-2 {
		transform: translateX(74px) rotate(9deg);
	}

	@media (min-width: 56.25rem) {
		.fan {
			margin-left: -4.375rem;
		}

		.fan-0 {
			transform: translateX(-92px) rotate(-9deg);
		}

		.fan-2 {
			transform: translateX(92px) rotate(9deg);
		}
	}
</style>
