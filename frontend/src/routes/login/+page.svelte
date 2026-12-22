<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { login, oidcLoginUrl, safeNext, setup } from '#lib/api/auth.ts';
	import { ApiError } from '#lib/api/client.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { isPackageFile, setupFromBackup, waitUntilBack } from '#lib/api/system.ts';
	import BrandMark from '#lib/components/BrandMark.svelte';
	import { i18n, localeNames, locales, t, type MessageKey } from '#lib/i18n/index.svelte.ts';
	import { KeyRound } from '@lucide/svelte';
	import { untrack } from 'svelte';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	const auth = $derived(data.auth);
	const next = $derived(safeNext(page.url.searchParams.get('next')));
	const oidcError = $derived(page.url.searchParams.get('error'));

	// The local admin is usually called admin; with Audiobookshelf accounts anyone can log in.
	let username = $state(untrack(() => (data.auth?.audiobookshelf ? '' : 'admin')));
	let password = $state('');
	let passwordRepeat = $state('');
	let setupCode = $state('');
	let busy = $state(false);
	let error = $state<string | null>(null);
	/** First start: take over a move package instead of creating an account (AP-233). */
	let takeover = $state(false);
	let takeoverFile = $state<File | null>(null);
	let takeoverDone = $state<'restarting' | 'manual' | null>(null);

	const knownErrors = new Set([
		'invalid_credentials',
		'invalid_setup_code',
		'invalid_password',
		'invalid_username',
		'throttled',
		'setup_done',
		'setup_required',
		'mismatch',
		'oidc_disabled',
		'oidc_unavailable',
		'oidc_state',
		'oidc_token',
		'oidc_forbidden',
		'oidc_denied',
		'oidc_provider',
		'abs_forbidden',
		'abs_unavailable'
	]);

	function message(code: string | null | undefined, params?: Record<string, number>): string {
		const key = knownErrors.has(code ?? '') ? `auth.error.${code}` : 'auth.error.unknown';
		return t(key as MessageKey, params);
	}

	function describe(cause: unknown): string {
		if (!(cause instanceof ApiError)) return message(null);
		if (cause.status === null) return t('error.network');
		if (cause.code === 'throttled') {
			const detail = (cause.detail as { detail?: { retry_after?: number } }).detail;
			return message('throttled', { seconds: detail?.retry_after ?? 60 });
		}
		return cause.code ? message(cause.code) : t('error.http', { status: cause.status });
	}

	// Keycloak only, if so configured: straight there, unless the form is asked for or failed.
	$effect(() => {
		if (
			auth?.oidc.auto_redirect &&
			!auth.setup_required &&
			!oidcError &&
			!page.url.searchParams.has('local')
		) {
			window.location.assign(oidcLoginUrl(next));
		}
	});

	async function submit(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		error = null;
		if (auth?.setup_required && password !== passwordRepeat) {
			error = message('mismatch');
			return;
		}
		busy = true;
		try {
			if (auth?.setup_required) await setup(setupCode, username, password);
			else await login(username, password);
			password = '';
			passwordRepeat = '';
			// eslint-disable-next-line svelte/no-navigation-without-resolve -- checked by safeNext()
			await goto(next, { invalidateAll: true });
		} catch (cause) {
			error = describe(cause);
		} finally {
			busy = false;
		}
	}

	async function submitTakeover(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		if (!takeoverFile) return;
		error = null;
		busy = true;
		try {
			const result = await setupFromBackup(
				setupCode,
				takeoverFile,
				isPackageFile(takeoverFile) ? password : null
			);
			password = '';
			takeoverDone = result.restarting ? 'restarting' : 'manual';
			if (result.restarting && (await waitUntilBack())) window.location.reload();
		} catch (cause) {
			// Code errors come with a code like the setup; file errors as plain text.
			error =
				cause instanceof ApiError && cause.code
					? describe(cause)
					: (problemOf(cause).message ?? describe(cause));
		} finally {
			busy = false;
		}
	}

	function switchMode(): void {
		takeover = !takeover;
		error = null;
		password = '';
		passwordRepeat = '';
	}

	const inputClass =
		'w-full rounded-md border border-border bg-surface px-3 py-2 text-fg focus:border-accent focus:outline-none';
</script>

<svelte:head>
	<title>{t('auth.login.title')} · {t('app.name')}</title>
</svelte:head>

<main class="flex min-h-screen items-center justify-center p-4">
	<div class="grid w-full max-w-sm gap-6">
		<div class="flex justify-center"><BrandMark large /></div>

		<section class="grid gap-5 rounded-lg border border-border bg-surface-raised p-6">
			<h1 class="text-lg font-medium">
				{auth?.setup_required
					? takeover
						? t('auth.takeover.title')
						: t('auth.setup.title')
					: t('auth.login.title')}
			</h1>

			{#if oidcError}
				<p class="text-sm text-danger" role="alert">{message(oidcError)}</p>
			{/if}

			{#if !auth}
				<p class="text-sm text-danger" role="alert">{t('error.network')}</p>
			{:else}
				{#if auth.oidc.enabled}
					<a
						href={oidcLoginUrl(next)}
						rel="external"
						class="flex items-center justify-center gap-2 rounded-md bg-accent px-3 py-2 font-medium text-accent-fg"
					>
						<KeyRound class="size-4" aria-hidden="true" />
						{t('auth.login.withProvider', { provider: auth.oidc.provider_name })}
					</a>
					<p class="text-center text-sm text-fg-muted">
						{auth.audiobookshelf ? t('auth.login.localOrAbs') : t('auth.login.local')}
					</p>
				{:else if auth.audiobookshelf && !auth.setup_required}
					<p class="text-sm text-fg-muted">{t('auth.login.absHint')}</p>
				{/if}

				{#if auth.setup_required && takeover}
					<p class="text-sm text-fg-muted">{t('auth.takeover.intro')}</p>
					{#if takeoverDone}
						<p class="text-sm text-ok" role="status" aria-live="polite">
							{takeoverDone === 'restarting'
								? t('auth.takeover.restarting')
								: t('auth.takeover.manualRestart')}
						</p>
					{:else}
						<form class="grid gap-4" onsubmit={submitTakeover}>
							<div class="grid gap-1 text-sm">
								<label for="takeover-code">{t('auth.setup.code')}</label>
								<input
									id="takeover-code"
									bind:value={setupCode}
									required
									autocomplete="off"
									spellcheck="false"
									aria-describedby="takeover-code-hint"
									class="{inputClass} font-mono uppercase"
								/>
								<p id="takeover-code-hint" class="text-fg-muted">{t('auth.setup.codeHint')}</p>
							</div>
							<div class="grid gap-1 text-sm">
								<label for="takeover-file">{t('auth.takeover.file')}</label>
								<input
									id="takeover-file"
									type="file"
									required
									accept=".audioarr,.tar"
									onchange={(event) => (takeoverFile = event.currentTarget.files?.[0] ?? null)}
									class="text-sm file:mr-3 file:rounded-md file:border file:border-border file:bg-surface file:px-3 file:py-1.5 file:text-fg"
								/>
							</div>
							{#if isPackageFile(takeoverFile)}
								<div class="grid gap-1 text-sm">
									<label for="takeover-password">{t('auth.takeover.password')}</label>
									<input
										id="takeover-password"
										type="password"
										bind:value={password}
										required
										autocomplete="off"
										class={inputClass}
									/>
								</div>
							{/if}
							{#if error}
								<p class="text-sm text-danger" role="alert">{error}</p>
							{/if}
							<button
								type="submit"
								disabled={busy || !takeoverFile}
								class="rounded-md bg-accent px-3 py-2 font-medium text-accent-fg disabled:opacity-60"
							>
								{busy ? t('auth.takeover.working') : t('auth.takeover.submit')}
							</button>
						</form>
					{/if}
					<button
						type="button"
						onclick={switchMode}
						disabled={busy || takeoverDone !== null}
						class="text-sm link disabled:opacity-60"
					>
						{t('auth.takeover.back')}
					</button>
				{:else}
					{#if auth.setup_required}
						<p class="text-sm text-fg-muted">{t('auth.setup.intro')}</p>
					{/if}

					<form class="grid gap-4" onsubmit={submit}>
						{#if auth.setup_required}
							<div class="grid gap-1 text-sm">
								<label for="setup-code">{t('auth.setup.code')}</label>
								<input
									id="setup-code"
									bind:value={setupCode}
									required
									autocomplete="off"
									spellcheck="false"
									aria-describedby="setup-code-hint"
									class="{inputClass} font-mono uppercase"
								/>
								<p id="setup-code-hint" class="text-fg-muted">{t('auth.setup.codeHint')}</p>
							</div>
						{/if}
						<div class="grid gap-1 text-sm">
							<label for="username">{t('auth.username')}</label>
							<input
								id="username"
								bind:value={username}
								required
								autocomplete="username"
								class={inputClass}
							/>
						</div>
						<div class="grid gap-1 text-sm">
							<label for="password">{t('auth.password')}</label>
							<input
								id="password"
								type="password"
								bind:value={password}
								required
								autocomplete={auth.setup_required ? 'new-password' : 'current-password'}
								aria-describedby={auth.setup_required ? 'password-hint' : undefined}
								class={inputClass}
							/>
							{#if auth.setup_required}
								<p id="password-hint" class="text-fg-muted">{t('auth.passwordRules')}</p>
							{/if}
						</div>
						{#if auth.setup_required}
							<div class="grid gap-1 text-sm">
								<label for="password-repeat">{t('auth.passwordRepeat')}</label>
								<input
									id="password-repeat"
									type="password"
									bind:value={passwordRepeat}
									required
									autocomplete="new-password"
									class={inputClass}
								/>
							</div>
						{/if}

						{#if error}
							<p class="text-sm text-danger" role="alert">{error}</p>
						{/if}

						<button
							type="submit"
							disabled={busy}
							class={[
								'rounded-md px-3 py-2 font-medium disabled:opacity-60',
								auth.oidc.enabled
									? 'border border-border bg-surface text-fg hover:bg-surface-sunken'
									: 'bg-accent text-accent-fg'
							]}
						>
							{auth.setup_required ? t('auth.setup.submit') : t('auth.login.submit')}
						</button>
					</form>
					{#if auth.setup_required}
						<button type="button" onclick={switchMode} class="text-sm link">
							{t('auth.takeover.switch')}
						</button>
					{/if}
				{/if}
			{/if}
		</section>

		<label class="flex items-center justify-center gap-2 text-sm text-fg-muted">
			{t('language.label')}
			<select
				bind:value={i18n.locale}
				class="rounded-md border border-border bg-surface-raised px-2 py-1 text-fg"
			>
				{#each locales as locale (locale)}
					<option value={locale}>{localeNames[locale]}</option>
				{/each}
			</select>
		</label>
	</div>
</main>
