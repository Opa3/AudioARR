<script lang="ts">
	import { listAdminDevices, testAdminDevices, type AdminDevice } from '#lib/api/notifications.ts';
	import { getOwnNotifications, removeDevice } from '#lib/api/personal.ts';
	import { formatRelative } from '#lib/format.ts';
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
	 * The devices that get the messages for the admins: sign this one up or off, all of them in a
	 * list, a test message. Sits below the switch of the channel "Push". Everyone signs off only
	 * their own devices.
	 */

	let devices = $state<AdminDevice[] | null>(null);
	let own = $state<ReadonlySet<number>>(new Set());
	let publicKey = $state('');
	let support = $state<PushSupport>('unsupported');
	let subscribed = $state(false);
	let busy = $state(false);
	let problem = $state<string | null>(null);
	let notice = $state<string | null>(null);

	const deviceName = (): string => nameOf(navigator.userAgent, t);

	async function load(): Promise<void> {
		const [mine, all] = await Promise.all([getOwnNotifications(), listAdminDevices()]);
		publicKey = mine.push_public_key;
		own = new Set(mine.devices.map((device) => device.id));
		devices = all;
	}

	async function run(action: () => Promise<void>): Promise<void> {
		busy = true;
		problem = null;
		notice = null;
		try {
			await action();
			await load();
		} catch (cause) {
			problem = pushProblem(cause, t);
		} finally {
			busy = false;
		}
	}

	onMount(() => {
		support = pushSupport();
		void run(async () => {
			subscribed = (await currentSubscription()) !== null;
			// The page says "on": make sure the server knows this browser too.
			if (subscribed) await syncPush(deviceName(), i18n.locale);
		});
	});

	const toggleThis = () =>
		run(async () => {
			if (subscribed) await disablePush();
			else await enablePush(publicKey, deviceName(), i18n.locale);
			subscribed = !subscribed;
		});

	const remove = (id: number) =>
		run(async () => {
			await removeDevice(id);
			subscribed = subscribed && (await currentSubscription()) !== null;
		});

	const test = () =>
		run(async () => {
			const result = await testAdminDevices();
			if (result.sent === 1) notice = t('adminPush.testSent.one');
			else if (result.sent > 1) notice = t('adminPush.testSent.many', { count: result.sent });
			if (result.failed.length > 0) problem = result.failed.join(' · ');
		});

	function delivered(device: AdminDevice): string {
		return device.last_success_at
			? t('personal.devices.lastSuccess', {
					when: formatRelative(device.last_success_at, i18n.locale)
				})
			: t('personal.devices.never');
	}

	const secondary =
		'rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken disabled:opacity-50';
</script>

<div class="grid grid-cols-1 gap-3 text-sm">
	<h3 class="font-semibold">{t('adminPush.devices')}</h3>

	{#if devices === null && !problem}
		<p class="text-fg-muted">{t('common.loading')}</p>
	{:else if devices?.length === 0}
		<p class="text-fg-muted">{t('adminPush.devices.empty')}</p>
	{:else if devices}
		<ul class="divide-y divide-border rounded-md border border-border">
			{#each devices as device (device.id)}
				{@const name = device.device ?? device.service}
				<li class="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
					<div class="grid min-w-0 gap-0.5">
						<span class="font-medium break-words">{name}</span>
						<span class="text-fg-muted">
							{t('adminPush.device', { login: device.login, delivered: delivered(device) })}
						</span>
						{#if device.last_error}
							<span class="break-words text-danger">{device.last_error}</span>
						{/if}
					</div>
					{#if own.has(device.id)}
						<button
							type="button"
							class={secondary}
							disabled={busy}
							onclick={() => remove(device.id)}
							aria-label={t('adminPush.removeLabel', { name })}
						>
							{t('personal.devices.remove')}
						</button>
					{/if}
				</li>
			{/each}
		</ul>
	{/if}

	{#if support !== 'supported'}
		<p class="text-fg-muted">{t(pushSupportText[support])}</p>
	{/if}
	<div class="flex flex-wrap gap-2 empty:hidden">
		{#if support === 'supported'}
			<button type="button" class={secondary} disabled={busy || !publicKey} onclick={toggleThis}>
				{subscribed ? t('adminPush.unsubscribe') : t('adminPush.subscribe')}
			</button>
		{/if}
		{#if devices && devices.length > 0}
			<button type="button" class={secondary} disabled={busy} onclick={test}>
				{t('adminPush.test')}
			</button>
		{/if}
	</div>
	<p class="text-fg-muted">{t('adminPush.own')}</p>

	{#if problem}
		<p class="text-danger" role="alert">{problem}</p>
	{/if}
	{#if notice}
		<p class="text-ok" role="status">{notice}</p>
	{/if}
</div>
