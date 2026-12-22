<script lang="ts">
	import {
		getOwnNotifications,
		personalEvents,
		removeDevice,
		saveOwnNotifications,
		sendOwnSummary,
		testDevices,
		weekdays,
		type OwnNotifications,
		type PersonalEvent,
		type Way,
		type Weekday
	} from '#lib/api/personal.ts';
	import { formatDateTime, formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import {
		currentSubscription,
		disablePush,
		enablePush,
		pushSupport,
		syncPush,
		type PushSupport
	} from '#lib/push/client.ts';
	import { deviceName as nameOf, pushProblem, pushSupportText } from '#lib/push/words.ts';
	import { onMount } from 'svelte';

	/**
	 * Own notifications (AP-192): push on this device, way, occasions, the weekly summary,
	 * language, devices.
	 */

	let own = $state<OwnNotifications | null>(null);
	let problem = $state<string | null>(null);
	let notice = $state<string | null>(null);
	let busy = $state(false);
	let support = $state<PushSupport>('unsupported');
	let subscribed = $state(false);

	let events = $state<PersonalEvent[]>([]);
	let way = $state<Way>('both');
	let newRequests = $state(true);
	let language = $state<'de' | 'en'>('de');
	let summaryOn = $state(false);
	let summaryDay = $state<Weekday>('monday');
	let summaryTime = $state('08:00');

	const deviceName = (): string => nameOf(navigator.userAgent, t);

	function take(value: OwnNotifications): void {
		own = value;
		events = [...value.events];
		way = value.way;
		newRequests = value.new_requests;
		language = value.stored ? value.language : i18n.locale;
		summaryOn = value.summary.enabled;
		summaryDay = value.summary.day;
		summaryTime = value.summary.time;
	}

	function fail(cause: unknown): void {
		problem = pushProblem(cause, t);
	}

	async function load(): Promise<void> {
		try {
			support = pushSupport();
			const subscription = await currentSubscription();
			subscribed = subscription !== null;
			// The page says "on": make sure the server knows this browser too.
			if (subscribed) await syncPush(deviceName(), i18n.locale);
			take(await getOwnNotifications());
			problem = null;
		} catch (cause) {
			fail(cause);
		}
	}

	onMount(load);

	// The page is long on a phone: an answer shows next to the button that asked for it.
	let place = $state<'top' | 'device' | 'summary' | 'save' | 'devices'>('top');

	async function run(at: typeof place, action: () => Promise<void>): Promise<void> {
		place = at;
		busy = true;
		problem = null;
		notice = null;
		try {
			await action();
		} catch (cause) {
			fail(cause);
		} finally {
			busy = false;
		}
	}

	const togglePush = () =>
		run('device', async () => {
			if (!own) return;
			if (subscribed) {
				await disablePush();
				subscribed = false;
			} else {
				await enablePush(own.push_public_key, deviceName(), language);
				subscribed = true;
			}
			take(await getOwnNotifications());
		});

	const sendTest = () =>
		run('device', async () => {
			const result = await testDevices();
			if (result.sent === 0 && result.failed.length === 0) notice = t('personal.push.testNone');
			else if (result.sent > 0) notice = t('personal.push.testSent');
			if (result.failed.length > 0) problem = result.failed.join(' · ');
			take(await getOwnNotifications());
		});

	const save = () =>
		run('save', async () => {
			take(
				await saveOwnNotifications({
					events,
					way,
					new_requests: newRequests,
					language,
					// An emptied time field falls back to what was saved.
					summary: {
						enabled: summaryOn,
						day: summaryDay,
						time: summaryTime || (own?.summary.time ?? '08:00')
					}
				})
			);
			notice = t('personal.saved');
		});

	const sendSummary = () =>
		run('summary', async () => {
			const result = await sendOwnSummary();
			if (result.skipped === 'no_way') problem = t('summary.noWay');
			else if (result.sent > 0) notice = t('summary.sent');
			else if (result.failed.length === 0) notice = t('summary.nothing');
			if (result.failed.length > 0) problem = result.failed.join(' · ');
			take(await getOwnNotifications());
		});

	const remove = (id: number) =>
		run('devices', async () => {
			await removeDevice(id);
			subscribed = (await currentSubscription()) !== null && subscribed;
			take(await getOwnNotifications());
		});

	/** The next summary in the server's time zone, in which the weekday and the time are meant. */
	function nextSummary(iso: string, zone: string): string {
		try {
			return new Intl.DateTimeFormat(i18n.locale, {
				dateStyle: 'medium',
				timeStyle: 'short',
				timeZone: zone
			}).format(new Date(iso));
		} catch {
			// A server without a named zone reports an offset the browser does not know.
			return formatDateTime(iso, i18n.locale);
		}
	}

	function toggleEvent(event: PersonalEvent, on: boolean): void {
		events = on ? [...events, event] : events.filter((entry) => entry !== event);
	}

	const box = 'rounded-lg border border-border bg-surface-raised';
	const secondary =
		'rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken disabled:opacity-50';
	const primary =
		'rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50';
</script>

{#snippet feedback(at: typeof place)}
	{#if place === at}
		{#if problem}
			<p class="rounded-md border border-danger px-3 py-2 text-sm text-danger" role="alert">
				{problem}
			</p>
		{/if}
		{#if notice}
			<p class="text-sm text-ok" role="status">{notice}</p>
		{/if}
	{/if}
{/snippet}

<div class="grid grid-cols-1 gap-4">
	{@render feedback('top')}

	<section class={box} aria-labelledby="push-device-title">
		<header class="border-b border-border px-4 py-3">
			<h2 id="push-device-title" class="font-semibold">{t('personal.thisDevice')}</h2>
		</header>
		<div class="grid gap-3 px-4 py-3 text-sm">
			{#if support === 'supported'}
				<p>{subscribed ? t('personal.push.on') : t('personal.push.off')}</p>
				<div class="flex flex-wrap gap-2">
					<button
						type="button"
						class={subscribed ? secondary : primary}
						disabled={busy || !own}
						onclick={togglePush}
					>
						{subscribed ? t('personal.push.disable') : t('personal.push.enable')}
					</button>
					{#if own && own.devices.length > 0}
						<button type="button" class={secondary} disabled={busy} onclick={sendTest}>
							{t('personal.push.test')}
						</button>
					{/if}
				</div>
			{:else}
				<p class="text-fg-muted">{t(pushSupportText[support])}</p>
			{/if}
			{@render feedback('device')}
		</div>
	</section>

	{#if own}
		<form
			class={box}
			aria-labelledby="personal-choice-title"
			onsubmit={(event) => {
				event.preventDefault();
				void save();
			}}
		>
			<header class="border-b border-border px-4 py-3">
				<h2 id="personal-choice-title" class="font-semibold">{t('personal.title')}</h2>
				<p class="mt-0.5 text-sm text-fg-muted">
					{own.stored ? t('personal.description') : t('personal.defaults')}
				</p>
			</header>
			<div class="grid gap-5 px-4 py-4 text-sm">
				<fieldset class="grid gap-1.5">
					<legend class="mb-1 font-medium">{t('personal.way')}</legend>
					{#each ['push', 'email', 'both'] as const as option (option)}
						<label class="flex items-center gap-2">
							<input
								type="radio"
								name="way"
								value={option}
								bind:group={way}
								class="accent-accent"
							/>
							{t(`personal.way.${option}`)}
						</label>
					{/each}
					<p class="text-fg-muted">
						{#if !own.email_enabled}
							{t('personal.email.off')}
						{:else if own.email}
							{t('personal.email.to', { email: own.email })}
						{:else}
							{t('personal.email.missing')}
						{/if}
					</p>
				</fieldset>

				<fieldset class="grid gap-1.5">
					<legend class="mb-1 font-medium">{t('personal.events')}</legend>
					{#each personalEvents as event (event)}
						<label class="flex items-center gap-2">
							<input
								type="checkbox"
								checked={events.includes(event)}
								onchange={(change) => toggleEvent(event, change.currentTarget.checked)}
								class="size-4 accent-accent"
							/>
							{t(`personal.event.${event}`)}
						</label>
					{/each}
				</fieldset>

				{#if own.can_approve}
					<div class="grid gap-0.5">
						<label class="flex items-center gap-2 font-medium">
							<input type="checkbox" bind:checked={newRequests} class="size-4 accent-accent" />
							{t('personal.newRequests')}
						</label>
						<p class="pl-6 text-fg-muted">{t('personal.newRequestsHelp')}</p>
					</div>
				{/if}

				<fieldset class="grid gap-1.5" data-testid="weekly-summary">
					<legend class="mb-1 font-medium">{t('summary.title')}</legend>
					<label class="flex items-center gap-2">
						<input type="checkbox" bind:checked={summaryOn} class="size-4 accent-accent" />
						{t('summary.enable')}
					</label>
					<p class="pl-6 text-fg-muted">{t('summary.help')}</p>
					{#if summaryOn}
						<div class="flex flex-wrap items-end gap-3 pt-1 pl-6">
							<div class="grid gap-1">
								<label for="summary-day" class="font-medium">{t('summary.day')}</label>
								<select
									id="summary-day"
									bind:value={summaryDay}
									class="h-9 rounded-md border border-border bg-surface px-3"
								>
									{#each weekdays as day (day)}
										<option value={day}>{t(`summary.day.${day}`)}</option>
									{/each}
								</select>
							</div>
							<div class="grid gap-1">
								<label for="summary-time" class="font-medium">{t('summary.time')}</label>
								<input
									id="summary-time"
									type="time"
									required
									bind:value={summaryTime}
									class="h-9 rounded-md border border-border bg-surface px-3"
								/>
							</div>
						</div>
						<p class="pl-6 text-fg-muted">
							{t('summary.timezone', { zone: own.timezone })}
							{#if own.summary.enabled && own.summary_next_at}
								{t('summary.next', { when: nextSummary(own.summary_next_at, own.timezone) })}
							{/if}
						</p>
					{/if}
					<div class="flex flex-wrap items-center gap-x-3 gap-y-1 pt-1 pl-6">
						<button type="button" class={secondary} disabled={busy} onclick={sendSummary}>
							{t('summary.sendNow')}
						</button>
						<span class="text-fg-muted">{t('summary.sendNowHelp')}</span>
					</div>
					{@render feedback('summary')}
				</fieldset>

				<div class="grid max-w-60 gap-1">
					<label for="personal-language" class="font-medium">{t('personal.language')}</label>
					<select
						id="personal-language"
						bind:value={language}
						class="rounded-md border border-border bg-surface px-3 py-1.5"
					>
						<option value="de">Deutsch</option>
						<option value="en">English</option>
					</select>
				</div>

				<div class="flex flex-wrap items-center gap-3">
					<button type="submit" class={primary} disabled={busy}>{t('personal.save')}</button>
					{@render feedback('save')}
				</div>
			</div>
		</form>

		<section class={box} aria-labelledby="personal-devices-title">
			<header class="border-b border-border px-4 py-3">
				<h2 id="personal-devices-title" class="font-semibold">{t('personal.devices')}</h2>
			</header>
			{#if own.devices.length === 0}
				<p class="px-4 py-3 text-sm text-fg-muted">{t('personal.devices.empty')}</p>
			{:else}
				<ul class="divide-y divide-border">
					{#each own.devices as device (device.id)}
						<li class="flex flex-wrap items-center justify-between gap-2 px-4 py-2 text-sm">
							<div class="grid gap-0.5">
								<span class="font-medium">{device.device ?? device.service}</span>
								<span class="text-fg-muted">
									{device.last_success_at
										? t('personal.devices.lastSuccess', {
												when: formatRelative(device.last_success_at, i18n.locale)
											})
										: t('personal.devices.never')}
								</span>
								{#if device.last_error}
									<span class="text-danger">{device.last_error}</span>
								{/if}
							</div>
							<button
								type="button"
								class={secondary}
								disabled={busy}
								onclick={() => remove(device.id)}
							>
								{t('personal.devices.remove')}
							</button>
						</li>
					{/each}
				</ul>
			{/if}
			<div class="px-4 empty:hidden">{@render feedback('devices')}</div>
		</section>
	{/if}
</div>
