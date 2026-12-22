<script lang="ts">
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { adminAreaUrl, oidcLoginUrl, safeNext } from '#lib/api/auth.ts';
	import BrandMark from '#lib/components/BrandMark.svelte';
	import { hasMessage, i18n, localeNames, locales, t } from '#lib/i18n/index.svelte.ts';
	import { KeyRound } from '@lucide/svelte';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	// The request app knows one way in: Keycloak (docs/portal.md). The local admin, the API key,
	// Audiobookshelf accounts and the proxy header belong to the admin area.
	const auth = $derived(data.auth);
	const next = $derived.by(() => {
		const asked = safeNext(page.url.searchParams.get('next'));
		return asked === '/' ? resolve('/app') : asked;
	});
	const error = $derived(page.url.searchParams.get('error'));
	const errorText = $derived.by(() => {
		if (!error) return null;
		const key = `auth.error.${error}`;
		return hasMessage(key) ? t(key) : t('auth.error.unknown');
	});
	const adminLogin = $derived.by(() => {
		const base = adminAreaUrl(auth, page.url.origin);
		return base ? `${base.replace(/\/$/, '')}/login` : null;
	});

	$effect(() => {
		if (auth?.oidc.enabled && auth.oidc.auto_redirect && !error) {
			window.location.assign(oidcLoginUrl(next));
		}
	});
</script>

<svelte:head>
	<title>{t('auth.login.title')} · {t('app.name')}</title>
</svelte:head>

<main class="flex min-h-screen items-center justify-center p-4">
	<div class="grid w-full max-w-sm gap-6">
		<div class="grid justify-items-center gap-2 text-center">
			<BrandMark large />
			<p class="text-fg-muted">{t('app.login.tagline')}</p>
		</div>

		<section class="grid gap-5 rounded-lg border border-border bg-surface-raised p-6">
			<h1 class="text-lg font-medium">{t('auth.login.title')}</h1>

			{#if errorText}
				<p class="text-sm text-danger" role="alert">{errorText}</p>
			{/if}

			{#if !auth}
				<p class="text-sm text-danger" role="alert">{t('error.network')}</p>
			{:else if auth.oidc.enabled}
				<a
					href={oidcLoginUrl(next)}
					rel="external"
					class="flex items-center justify-center gap-2 rounded-md bg-accent px-3 py-2 font-medium text-accent-fg"
				>
					<KeyRound class="size-4" aria-hidden="true" />
					{t('auth.login.withProvider', { provider: auth.oidc.provider_name })}
				</a>
			{:else}
				<p class="text-sm text-fg-muted">
					{t('app.login.notSetUp', { provider: auth.oidc.provider_name })}
				</p>
			{/if}
		</section>

		<div class="flex items-center justify-between gap-3 text-sm text-fg-muted">
			{#if adminLogin}
				<!-- eslint-disable svelte/no-navigation-without-resolve -- may be another address -->
				<a href={adminLogin} data-sveltekit-reload class="hover:text-fg hover:underline"
					>{t('app.login.admin')}</a
				>
				<!-- eslint-enable svelte/no-navigation-without-resolve -->
			{:else}
				<span></span>
			{/if}
			<select
				bind:value={i18n.locale}
				aria-label={t('language.label')}
				class="rounded-md border border-border bg-surface-raised px-2 py-1 text-fg"
			>
				{#each locales as locale (locale)}
					<option value={locale}>{localeNames[locale]}</option>
				{/each}
			</select>
		</div>
	</div>
</main>
