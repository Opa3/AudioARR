<script lang="ts">
	import {
		commaList,
		updateProxyAuth,
		type ProxyAuthSettings,
		type ProxyAuthUpdate
	} from '#lib/api/auth.ts';
	import { ApiError } from '#lib/api/client.ts';
	import { t } from '#lib/i18n/index.svelte.ts';

	let {
		settings,
		onsaved
	}: {
		settings: ProxyAuthSettings;
		onsaved: (saved: ProxyAuthSettings) => void;
	} = $props();

	let form = $state({
		enabled: false,
		trusted_proxies: '',
		user_header: '',
		groups_header: '',
		email_header: '',
		allowed_groups: '',
		admin_groups: ''
	});
	let busy = $state(false);
	let message = $state<{ ok: boolean; text: string } | null>(null);
	let errors = $state<Record<string, string>>({});

	// The form follows the saved settings, also after saving.
	$effect(() => {
		form = {
			enabled: settings.enabled,
			trusted_proxies: settings.trusted_proxies.join(', '),
			user_header: settings.user_header,
			groups_header: settings.groups_header,
			email_header: settings.email_header,
			allowed_groups: settings.allowed_groups.join(', '),
			admin_groups: settings.admin_groups.join(', ')
		};
		errors = {};
	});

	function changes(): ProxyAuthUpdate {
		return {
			...form,
			trusted_proxies: commaList(form.trusted_proxies),
			allowed_groups: commaList(form.allowed_groups),
			admin_groups: commaList(form.admin_groups)
		};
	}

	async function save(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		busy = true;
		message = null;
		errors = {};
		try {
			onsaved(await updateProxyAuth(changes()));
			message = { ok: true, text: t('settings.saved') };
		} catch (cause) {
			const status = cause instanceof ApiError ? cause.status : null;
			const detail = cause instanceof ApiError ? (cause.detail as { detail?: unknown }) : null;
			if (detail?.detail && typeof detail.detail === 'object') {
				errors = detail.detail as Record<string, string>;
			}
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

	const inputClass = 'rounded-md border border-border bg-surface px-3 py-1.5 text-sm';
</script>

{#snippet field(
	id: string,
	name: Exclude<keyof typeof form, 'enabled'>,
	label: string,
	hint: string | null,
	placeholder = ''
)}
	<div class="grid gap-1">
		<label for={id} class="text-sm font-medium">{label}</label>
		<input
			{id}
			bind:value={form[name]}
			{placeholder}
			spellcheck="false"
			autocomplete="off"
			class={inputClass}
		/>
		{#if errors[name]}<p class="text-sm text-danger">{errors[name]}</p>{/if}
		{#if hint}<p class="text-sm text-fg-muted">{hint}</p>{/if}
	</div>
{/snippet}

<section id="security-proxy" class="rounded-lg border border-border bg-surface-raised">
	<header class="border-b border-border px-4 py-3">
		<h2 class="font-semibold">{t('security.proxy.title')}</h2>
		<p class="mt-0.5 text-sm text-fg-muted">{t('security.proxy.text')}</p>
	</header>
	<form novalidate onsubmit={save} class="grid gap-4 px-4 py-4">
		<label class="flex items-center gap-2 text-sm font-medium">
			<input type="checkbox" bind:checked={form.enabled} class="size-4 accent-accent" />
			{t('security.proxy.enabled')}
		</label>

		{@render field(
			'proxy-trusted',
			'trusted_proxies',
			t('security.proxy.trusted'),
			settings.request_peer
				? t('security.proxy.trustedHintPeer', { peer: settings.request_peer })
				: t('security.proxy.trustedHint'),
			'172.18.0.5'
		)}

		<div class="grid items-start gap-4 sm:grid-cols-3">
			{@render field('proxy-user', 'user_header', t('security.proxy.userHeader'), null)}
			{@render field('proxy-groups', 'groups_header', t('security.proxy.groupsHeader'), null)}
			{@render field('proxy-email', 'email_header', t('security.proxy.emailHeader'), null)}
		</div>
		<p class="text-sm text-fg-muted">{t('security.proxy.headersHint')}</p>

		{@render field(
			'proxy-allowed',
			'allowed_groups',
			t('security.oidc.allowedGroups'),
			t('security.proxy.allowedGroupsHint')
		)}
		{@render field(
			'proxy-admins',
			'admin_groups',
			t('security.oidc.adminGroups'),
			t('security.proxy.adminGroupsHint')
		)}

		<p class="text-sm text-warn">{t('security.proxy.warning')}</p>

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
