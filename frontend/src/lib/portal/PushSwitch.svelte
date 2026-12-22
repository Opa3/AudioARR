<script lang="ts">
	import { getOwnNotifications, type OwnNotifications } from '#lib/api/personal.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import {
		currentSubscription,
		disablePush,
		enablePush,
		pushSupport,
		type PushSupport
	} from '#lib/push/client.ts';
	import { deviceName, portalPushProblem, portalPushSupportText } from '#lib/push/words.ts';
	import { onMount } from 'svelte';

	/**
	 * Push messages on this device, as one switch in the profile of the request app, in its words
	 * (no HTTPS, no service worker, no error of the browser). The page of the own messages holds
	 * the rest: the way, the occasions, the other devices. It flips at once, as the prototype's
	 * choices in the profile do: nothing slides or fades when it learns its state after loading.
	 */

	const labelId = $props.id();
	let support = $state<PushSupport>('unsupported');
	/** `null`: not known yet. */
	let on = $state<boolean | null>(null);
	let own = $state.raw<OwnNotifications | null>(null);
	let busy = $state(false);
	let problem = $state<string | null>(null);

	onMount(async () => {
		support = pushSupport();
		if (support !== 'supported') return;
		try {
			on = (await currentSubscription()) !== null;
			own = await getOwnNotifications();
		} catch (cause) {
			problem = portalPushProblem(cause, t);
		}
	});

	async function toggle(): Promise<void> {
		if (!own || on === null) return;
		busy = true;
		problem = null;
		try {
			if (on) {
				await disablePush();
				on = false;
			} else {
				const language = own.stored ? own.language : i18n.locale;
				await enablePush(own.push_public_key, deviceName(navigator.userAgent, t), language);
				on = true;
			}
		} catch (cause) {
			problem = portalPushProblem(cause, t);
		} finally {
			busy = false;
		}
	}
</script>

{#if support === 'supported'}
	<div
		class="flex min-h-button items-center justify-between gap-4 rounded-panel border border-border bg-surface-raised px-4"
	>
		<span id={labelId} class="font-semibold">{t('portal.profile.push')}</span>
		<button
			type="button"
			role="switch"
			aria-checked={on === true}
			aria-labelledby={labelId}
			disabled={busy || on === null || own === null}
			onclick={toggle}
			class={[
				'relative h-7 w-12 shrink-0 rounded-full border disabled:opacity-60',
				on ? 'border-accent bg-accent' : 'border-border-strong bg-surface-hover'
			]}
		>
			<span
				class={[
					'absolute top-1/2 left-0.5 size-5 -translate-y-1/2 rounded-full',
					on ? 'translate-x-5 bg-accent-fg' : 'bg-fg-muted'
				]}
				aria-hidden="true"
			></span>
		</button>
	</div>
{:else}
	<p class="text-sm text-fg-muted">{t(portalPushSupportText[support])}</p>
{/if}
{#if problem}
	<p class="text-sm text-danger" role="alert">{problem}</p>
{/if}
