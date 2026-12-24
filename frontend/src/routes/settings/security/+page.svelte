<script lang="ts">
	import {
		changePassword,
		createApiKey,
		deleteApiKey,
		getAuthSettings,
		revokeSessions,
		testOidc,
		updateOidc,
		type AuthSettings,
		type OidcUpdate
	} from '#lib/api/auth.ts';
	import { ApiError } from '#lib/api/client.ts';
	import type { ConnectionCheck } from '#lib/api/settings.ts';
	import { t, type MessageKey } from '#lib/i18n/index.svelte.ts';
	import AbsLoginPanel from '#lib/settings/AbsLoginPanel.svelte';
	import ProxyLoginPanel from '#lib/settings/ProxyLoginPanel.svelte';
	import SecretField from '#lib/settings/SecretField.svelte';
	import TestResult from '#lib/settings/TestResult.svelte';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { Copy } from '@lucide/svelte';
	import { onMount } from 'svelte';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	const user = $derived(data.auth?.user ?? null);

	let settings = $state<AuthSettings | null>(null);
	let loadError = $state<ApiError | null>(null);

	async function load(): Promise<void> {
		loadError = null;
		try {
			settings = await getAuthSettings();
			resetOidcForm();
		} catch (cause) {
			loadError = cause instanceof ApiError ? cause : new ApiError(null);
		}
	}

	onMount(load);

	function describe(cause: unknown): string {
		if (!(cause instanceof ApiError)) return t('auth.error.unknown');
		if (cause.status === null) return t('error.network');
		if (cause.code === 'throttled') {
			const detail = (cause.detail as { detail?: { retry_after?: number } }).detail;
			return t('auth.error.throttled', { seconds: detail?.retry_after ?? 60 });
		}
		if (cause.code && cause.code.startsWith('invalid_')) {
			return t(`auth.error.${cause.code}` as MessageKey);
		}
		if (cause.status === 422) return t('settings.invalid');
		return t('error.http', { status: cause.status });
	}

	// ----------------------------------------------------------------------- password

	let currentPassword = $state('');
	let newPassword = $state('');
	let repeatPassword = $state('');
	let passwordBusy = $state(false);
	let passwordMessage = $state<{ ok: boolean; text: string } | null>(null);
	const needsCurrent = $derived(user?.method !== 'oidc');

	async function submitPassword(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		passwordMessage = null;
		if (newPassword !== repeatPassword) {
			passwordMessage = { ok: false, text: t('auth.error.mismatch') };
			return;
		}
		passwordBusy = true;
		try {
			await changePassword(needsCurrent ? currentPassword : null, newPassword);
			currentPassword = newPassword = repeatPassword = '';
			passwordMessage = { ok: true, text: t('security.account.changed') };
		} catch (cause) {
			passwordMessage = { ok: false, text: describe(cause) };
		} finally {
			passwordBusy = false;
		}
	}

	// ------------------------------------------------------------------------ API key

	let newKey = $state<string | null>(null);
	let copied = $state(false);
	let keyBusy = $state(false);
	let keyError = $state('');

	async function makeKey(): Promise<void> {
		if (settings?.api_key_set && !window.confirm(t('security.apiKey.replaceConfirm'))) return;
		keyBusy = true;
		keyError = '';
		try {
			newKey = await createApiKey();
			copied = false;
			if (settings) settings.api_key_set = true;
		} catch (cause) {
			keyError = describe(cause);
		} finally {
			keyBusy = false;
		}
	}

	async function removeKey(): Promise<void> {
		if (!window.confirm(t('security.apiKey.deleteConfirm'))) return;
		keyBusy = true;
		keyError = '';
		try {
			await deleteApiKey();
			newKey = null;
			if (settings) settings.api_key_set = false;
		} catch (cause) {
			keyError = describe(cause);
		} finally {
			keyBusy = false;
		}
	}

	async function copy(text: string): Promise<void> {
		try {
			await navigator.clipboard.writeText(text);
			copied = true;
		} catch {
			copied = false;
		}
	}

	// --------------------------------------------------------------------------- OIDC

	let oidc = $state({
		enabled: false,
		issuer_url: '',
		client_id: '',
		provider_name: '',
		username_claim: '',
		public_url: '',
		auto_redirect: false,
		logout_at_provider: false
	});
	let clientSecret = $state('');
	let secretRemoved = $state(false);
	let oidcBusy = $state(false);
	let oidcMessage = $state<{ ok: boolean; text: string } | null>(null);
	let oidcErrors = $state<Record<string, string>>({});
	let check = $state<ConnectionCheck | null>(null);
	let testing = $state(false);

	function resetOidcForm(): void {
		if (!settings) return;
		const saved = settings.oidc;
		oidc = {
			enabled: saved.enabled,
			issuer_url: saved.issuer_url,
			client_id: saved.client_id,
			provider_name: saved.provider_name,
			username_claim: saved.username_claim,
			public_url: saved.public_url,
			auto_redirect: saved.auto_redirect,
			logout_at_provider: saved.logout_at_provider ?? false
		};
		clientSecret = '';
		secretRemoved = false;
		oidcErrors = {};
	}

	/** Pages Keycloak may send the browser back to after its logout. */
	const logoutTargets = $derived.by(() => {
		const base = (oidc.public_url || page.url.origin).replace(/\/+$/, '');
		const targets = [`${base}/login`, `${base}/app/login`];
		const appUrl = data.auth?.app_url;
		if (appUrl) targets.push(`${appUrl.replace(/\/+$/, '')}/app/login`);
		return targets;
	});

	// Admin and allowed groups moved to the roles (AP-180): the form leaves them alone.
	function oidcChanges(): OidcUpdate {
		const changes: OidcUpdate = { ...oidc };
		if (secretRemoved) changes.client_secret = '';
		else if (clientSecret.trim()) changes.client_secret = clientSecret.trim();
		return changes;
	}

	async function saveOidc(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		oidcBusy = true;
		oidcMessage = null;
		oidcErrors = {};
		check = null;
		try {
			const saved = await updateOidc(oidcChanges());
			if (settings) settings.oidc = saved;
			resetOidcForm();
			oidcMessage = { ok: true, text: t('settings.saved') };
		} catch (cause) {
			const detail = cause instanceof ApiError ? (cause.detail as { detail?: unknown }) : null;
			if (detail?.detail && typeof detail.detail === 'object') {
				oidcErrors = detail.detail as Record<string, string>;
			}
			oidcMessage = { ok: false, text: describe(cause) };
		} finally {
			oidcBusy = false;
		}
	}

	async function runTest(): Promise<void> {
		testing = true;
		check = null;
		try {
			const result = await testOidc();
			check = { ...result, version: null, missing: [] };
		} catch (cause) {
			check = { ok: false, message: describe(cause), version: null, missing: [] };
		} finally {
			testing = false;
		}
	}

	// ----------------------------------------------------------------------- sessions

	let sessionsMessage = $state<{ ok: boolean; text: string } | null>(null);

	async function signOutEverywhere(): Promise<void> {
		sessionsMessage = null;
		try {
			await revokeSessions();
			sessionsMessage = { ok: true, text: t('security.sessions.revoked') };
		} catch (cause) {
			sessionsMessage = { ok: false, text: describe(cause) };
		}
	}

	const inputClass = 'rounded-md border border-border bg-surface px-3 py-1.5 text-sm';
	const primaryButton =
		'rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50';
	const secondaryButton =
		'rounded-md border border-border px-3 py-1.5 text-sm font-medium hover:bg-surface-sunken disabled:opacity-50';
</script>

{#snippet feedback(message: { ok: boolean; text: string } | null)}
	<p class="text-sm" aria-live="polite">
		{#if message}
			<span class={message.ok ? 'text-ok' : 'text-danger'}>{message.text}</span>
		{/if}
	</p>
{/snippet}

{#snippet card(title: MessageKey, text: string)}
	<header class="border-b border-border px-4 py-3">
		<h2 class="font-semibold">{t(title)}</h2>
		<p class="mt-0.5 text-sm text-fg-muted">{text}</p>
	</header>
{/snippet}

{#if loadError}
	<div class="grid justify-items-start gap-3" role="alert">
		<p class="text-danger">
			{loadError.status === null
				? t('error.network')
				: t('error.http', { status: loadError.status })}
		</p>
		<button type="button" onclick={load} class={primaryButton}>{t('common.retry')}</button>
	</div>
{:else if !settings}
	<p class="text-fg-muted">{t('common.loading')}</p>
{:else}
	<div class="grid max-w-3xl grid-cols-1 gap-6">
		<!-- Keycloak -->
		<section id="security-oidc" class="rounded-lg border border-border bg-surface-raised">
			{@render card('security.oidc.title', t('security.oidc.text'))}
			<form novalidate onsubmit={saveOidc} class="grid grid-cols-1 gap-4 px-4 py-4">
				<label class="flex items-center gap-2 text-sm font-medium">
					<input type="checkbox" bind:checked={oidc.enabled} class="size-4 accent-accent" />
					{t('security.oidc.enabled')}
				</label>

				<div class="grid gap-1">
					<label for="oidc-issuer" class="text-sm font-medium">{t('security.oidc.issuer')}</label>
					<input
						id="oidc-issuer"
						type="url"
						bind:value={oidc.issuer_url}
						spellcheck="false"
						autocomplete="off"
						class={inputClass}
					/>
					{#if oidcErrors.issuer_url}<p class="text-sm text-danger">{oidcErrors.issuer_url}</p>{/if}
					<p class="text-sm text-fg-muted">{t('security.oidc.issuerHint')}</p>
				</div>

				<div class="grid gap-1">
					<label for="oidc-client" class="text-sm font-medium">{t('security.oidc.clientId')}</label>
					<input
						id="oidc-client"
						bind:value={oidc.client_id}
						spellcheck="false"
						autocomplete="off"
						class={inputClass}
					/>
				</div>

				<SecretField
					id="oidc-secret"
					label={t('security.oidc.clientSecret')}
					isSet={settings.oidc.client_secret_set}
					bind:value={clientSecret}
					bind:removed={secretRemoved}
					error={oidcErrors.client_secret}
				/>

				<div class="grid grid-cols-1 gap-1">
					<span class="text-sm font-medium">{t('security.oidc.redirectUri')}</span>
					<div class="flex gap-2">
						<code
							class="min-w-0 flex-1 truncate rounded-md border border-border bg-surface-sunken px-3 py-1.5 text-sm"
							>{settings.oidc.redirect_uri}</code
						>
						<button
							type="button"
							onclick={() => copy(settings?.oidc.redirect_uri ?? '')}
							class={secondaryButton}
							aria-label={t('security.copy')}
						>
							<Copy class="size-4" aria-hidden="true" />
						</button>
					</div>
				</div>

				{#if settings.oidc.app_redirect_uri}
					<div class="grid grid-cols-1 gap-1">
						<span class="text-sm font-medium">{t('security.oidc.appRedirectUri')}</span>
						<div class="flex gap-2">
							<code
								class="min-w-0 flex-1 truncate rounded-md border border-border bg-surface-sunken px-3 py-1.5 text-sm"
								>{settings.oidc.app_redirect_uri}</code
							>
							<button
								type="button"
								onclick={() => copy(settings?.oidc.app_redirect_uri ?? '')}
								class={secondaryButton}
								aria-label={t('security.copy')}
							>
								<Copy class="size-4" aria-hidden="true" />
							</button>
						</div>
					</div>
				{/if}

				<p class="rounded-md border border-border bg-surface-sunken px-3 py-2 text-sm">
					{t('security.oidc.rolesHint')}
					<a href={resolve('/settings/roles')} class="link">
						{t('security.oidc.rolesLink')}
					</a>
				</p>

				<div class="grid items-start gap-4 sm:grid-cols-2">
					<div class="grid gap-1">
						<label for="oidc-name" class="text-sm font-medium"
							>{t('security.oidc.providerName')}</label
						>
						<input id="oidc-name" bind:value={oidc.provider_name} class={inputClass} />
					</div>
					<div class="grid gap-1">
						<label for="oidc-claim" class="text-sm font-medium"
							>{t('security.oidc.usernameClaim')}</label
						>
						<input
							id="oidc-claim"
							bind:value={oidc.username_claim}
							spellcheck="false"
							class={inputClass}
						/>
					</div>
				</div>

				<div class="grid gap-1">
					<label for="oidc-public" class="text-sm font-medium">{t('security.oidc.publicUrl')}</label
					>
					<input
						id="oidc-public"
						type="url"
						bind:value={oidc.public_url}
						placeholder="https://audioarr.example.com"
						spellcheck="false"
						class={inputClass}
					/>
					{#if oidcErrors.public_url}<p class="text-sm text-danger">{oidcErrors.public_url}</p>{/if}
					<p class="text-sm text-fg-muted">{t('security.oidc.publicUrlHint')}</p>
				</div>

				<label class="flex items-center gap-2 text-sm font-medium">
					<input type="checkbox" bind:checked={oidc.auto_redirect} class="size-4 accent-accent" />
					{t('security.oidc.autoRedirect')}
				</label>

				<div class="grid gap-1">
					<label class="flex items-center gap-2 text-sm font-medium">
						<input
							type="checkbox"
							bind:checked={oidc.logout_at_provider}
							class="size-4 accent-accent"
						/>
						{t('security.oidc.logoutAtProvider')}
					</label>
					<p class="text-sm text-fg-muted">
						{t('security.oidc.logoutAtProviderHint', { urls: logoutTargets.join(', ') })}
					</p>
				</div>

				{#if check}
					<TestResult {check} labelOf={(name) => name} />
				{/if}

				<div class="flex flex-wrap items-center gap-2 border-t border-border pt-4">
					<button type="submit" disabled={oidcBusy} class={primaryButton}>
						{oidcBusy ? t('settings.saving') : t('settings.save')}
					</button>
					<button type="button" onclick={runTest} disabled={testing} class={secondaryButton}>
						{testing ? t('settings.testing') : t('settings.test')}
					</button>
					{@render feedback(oidcMessage)}
				</div>
			</form>
		</section>

		<AbsLoginPanel
			settings={settings.audiobookshelf}
			onsaved={(saved) => {
				if (settings) settings.audiobookshelf = saved;
			}}
		/>

		<ProxyLoginPanel
			settings={settings.proxy}
			onsaved={(saved) => {
				if (settings) settings.proxy = saved;
			}}
		/>

		<!-- Local admin account -->
		<section id="security-account" class="rounded-lg border border-border bg-surface-raised">
			{@render card(
				'security.account.title',
				t('security.account.text', { name: settings.admin_username })
			)}
			<form onsubmit={submitPassword} class="grid grid-cols-1 gap-4 px-4 py-4">
				{#if needsCurrent}
					<div class="grid gap-1">
						<label for="pw-current" class="text-sm font-medium"
							>{t('security.account.current')}</label
						>
						<input
							id="pw-current"
							type="password"
							bind:value={currentPassword}
							required
							autocomplete="current-password"
							class={inputClass}
						/>
					</div>
				{:else}
					<p class="text-sm text-fg-muted">
						{t('security.account.oidcHint', { provider: settings.oidc.provider_name })}
					</p>
				{/if}
				<div class="grid items-start gap-4 sm:grid-cols-2">
					<div class="grid gap-1">
						<label for="pw-new" class="text-sm font-medium">{t('security.account.new')}</label>
						<input
							id="pw-new"
							type="password"
							bind:value={newPassword}
							required
							autocomplete="new-password"
							class={inputClass}
						/>
						<p class="text-sm text-fg-muted">{t('auth.passwordRules')}</p>
					</div>
					<div class="grid gap-1">
						<label for="pw-repeat" class="text-sm font-medium">{t('security.account.repeat')}</label
						>
						<input
							id="pw-repeat"
							type="password"
							bind:value={repeatPassword}
							required
							autocomplete="new-password"
							class={inputClass}
						/>
					</div>
				</div>
				<div class="flex flex-wrap items-center gap-2 border-t border-border pt-4">
					<button type="submit" disabled={passwordBusy} class={primaryButton}>
						{t('security.account.submit')}
					</button>
					{@render feedback(passwordMessage)}
				</div>
			</form>
		</section>

		<!-- API key -->
		<section id="security-api-key" class="rounded-lg border border-border bg-surface-raised">
			{@render card('security.apiKey.title', t('security.apiKey.text'))}
			<div class="grid grid-cols-1 gap-4 px-4 py-4">
				<p class="text-sm">
					{settings.api_key_set ? t('security.apiKey.set') : t('security.apiKey.none')}
				</p>
				{#if newKey}
					<div class="grid grid-cols-1 gap-1">
						<p class="text-sm text-warn">{t('security.apiKey.created')}</p>
						<div class="flex gap-2">
							<input
								readonly
								value={newKey}
								aria-label={t('security.apiKey.title')}
								class="{inputClass} min-w-0 flex-1 font-mono"
								onfocus={(event) => event.currentTarget.select()}
							/>
							<button type="button" onclick={() => copy(newKey ?? '')} class={secondaryButton}>
								{copied ? t('security.copied') : t('security.copy')}
							</button>
						</div>
					</div>
				{/if}
				<div class="flex flex-wrap items-center gap-2 border-t border-border pt-4">
					<button type="button" onclick={makeKey} disabled={keyBusy} class={primaryButton}>
						{settings.api_key_set ? t('security.apiKey.replace') : t('security.apiKey.create')}
					</button>
					{#if settings.api_key_set}
						<button type="button" onclick={removeKey} disabled={keyBusy} class={secondaryButton}>
							{t('security.apiKey.delete')}
						</button>
					{/if}
					{#if keyError}<p class="text-sm text-danger">{keyError}</p>{/if}
				</div>
			</div>
		</section>

		<!-- Sessions -->
		<section id="security-sessions" class="rounded-lg border border-border bg-surface-raised">
			{@render card('security.sessions.title', t('security.sessions.text'))}
			<div class="flex flex-wrap items-center gap-2 px-4 py-4">
				<button type="button" onclick={signOutEverywhere} class={secondaryButton}>
					{t('security.sessions.revoke')}
				</button>
				{@render feedback(sessionsMessage)}
			</div>
		</section>
	</div>
{/if}
