<script lang="ts">
	import { resolve } from '$app/paths';
	import {
		absAccess,
		absAccountTypes,
		absTypes,
		updateAbsLogin,
		type AbsAccess,
		type AbsLoginSettings
	} from '#lib/api/auth.ts';
	import { ApiError } from '#lib/api/client.ts';
	import { t, type MessageKey } from '#lib/i18n/index.svelte.ts';

	let {
		settings,
		onsaved
	}: {
		settings: AbsLoginSettings;
		onsaved: (saved: AbsLoginSettings) => void;
	} = $props();

	let enabled = $state(false);
	let access = $state(
		absAccess({ enabled: false, admin_types: [], user_types: [], server_url: '' })
	);
	let busy = $state(false);
	let message = $state<{ ok: boolean; text: string } | null>(null);

	// The form follows the saved settings, also after saving.
	$effect(() => {
		enabled = settings.enabled;
		access = absAccess(settings);
	});

	const choices: AbsAccess[] = ['admin', 'none'];

	async function save(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		busy = true;
		message = null;
		try {
			const saved = await updateAbsLogin({ enabled, ...absTypes(access) });
			onsaved(saved);
			message = { ok: true, text: t('settings.saved') };
		} catch (cause) {
			const status = cause instanceof ApiError ? cause.status : null;
			message = {
				ok: false,
				text:
					status === null
						? t('error.network')
						: status === 422
							? t('settings.invalid')
							: t('error.http', { status })
			};
		} finally {
			busy = false;
		}
	}

	const selectClass = 'rounded-md border border-border bg-surface px-2 py-1 text-sm';
</script>

<section id="security-abs" class="rounded-lg border border-border bg-surface-raised">
	<header class="border-b border-border px-4 py-3">
		<h2 class="font-semibold">{t('security.abs.title')}</h2>
		<p class="mt-0.5 text-sm text-fg-muted">{t('security.abs.text')}</p>
	</header>
	<form onsubmit={save} class="grid gap-4 px-4 py-4">
		<label class="flex items-center gap-2 text-sm font-medium">
			<input type="checkbox" bind:checked={enabled} class="size-4 accent-accent" />
			{t('security.abs.enabled')}
		</label>

		{#if !settings.server_url}
			<p class="text-sm text-warn">
				{t('security.abs.noServer')}
				<a href={resolve('/settings/connections')} class="underline"
					>{t('settings.tab.connections')}</a
				>
			</p>
		{:else}
			<p class="text-sm text-fg-muted">
				{t('security.abs.server', { url: settings.server_url })}
			</p>
		{/if}

		<fieldset class="grid gap-2">
			<legend class="mb-1 text-sm font-medium">{t('security.abs.types')}</legend>
			{#each absAccountTypes as type (type)}
				<div class="flex flex-wrap items-center justify-between gap-2 text-sm">
					<label for="abs-type-{type}">{t(`security.abs.type.${type}` as MessageKey)}</label>
					<select id="abs-type-{type}" bind:value={access[type]} class={selectClass}>
						{#each choices as choice (choice)}
							<option value={choice}>{t(`security.abs.access.${choice}` as MessageKey)}</option>
						{/each}
					</select>
				</div>
			{/each}
		</fieldset>

		<p class="text-sm text-fg-muted">{t('security.abs.hint')}</p>

		<div class="flex flex-wrap items-center gap-2 border-t border-border pt-4">
			<button
				type="submit"
				disabled={busy}
				class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50"
			>
				{busy ? t('settings.saving') : t('settings.save')}
			</button>
			<p class="text-sm" aria-live="polite">
				{#if message}
					<span class={message.ok ? 'text-ok' : 'text-danger'}>{message.text}</span>
				{/if}
			</p>
		</div>
	</form>
</section>
