<script lang="ts">
	import { problemOf } from '#lib/api/problems.ts';
	import {
		setAbsLink,
		type AbsAccount,
		type AbsLinkChange,
		type PortalUser
	} from '#lib/api/users.ts';
	import { t, type MessageKey } from '#lib/i18n/index.svelte.ts';

	/**
	 * The Audiobookshelf account of one person (AP-173): automatic by the rules, none, or one
	 * picked by hand. An account that belongs to someone else cannot be picked.
	 */
	let {
		user,
		accounts,
		onchange
	}: { user: PortalUser; accounts: AbsAccount[]; onchange: (user: PortalUser) => void } = $props();

	let busy = $state(false);
	let problem = $state<string | null>(null);
	let saved = $state(false);

	const value = $derived(
		!user.abs_link_manual ? 'auto' : user.abs_user_id ? `id:${user.abs_user_id}` : 'none'
	);

	const autoText = $derived(
		user.abs_link_manual
			? t('users.abs.auto')
			: user.abs_username
				? t('users.abs.autoLinked', { name: user.abs_username })
				: t('users.abs.autoNone')
	);

	const typeLabel: Record<string, MessageKey> = {
		root: 'users.abs.type.root',
		admin: 'users.abs.type.admin',
		user: 'users.abs.type.user',
		guest: 'users.abs.type.guest'
	};

	function accountText(account: AbsAccount): string {
		const type = typeLabel[account.type];
		return [
			account.username,
			account.email,
			type ? t(type) : account.type,
			account.has_openid_link ? t('users.abs.keycloak') : null,
			account.is_active ? null : t('users.abs.inactive'),
			account.linked_login && account.linked_login !== user.login
				? t('users.abs.linkedTo', { login: account.linked_login })
				: null
		]
			.filter(Boolean)
			.join(' · ');
	}

	async function pick(event: Event): Promise<void> {
		const select = event.currentTarget as HTMLSelectElement;
		const picked = select.value;
		const change: AbsLinkChange =
			picked === 'auto'
				? { automatic: true }
				: { abs_user_id: picked === 'none' ? null : picked.slice(3) };
		busy = true;
		problem = null;
		saved = false;
		try {
			onchange(await setAbsLink(user.id, change));
			saved = true;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
			select.value = value;
		} finally {
			busy = false;
		}
	}
</script>

<div class="grid content-start gap-1">
	<label for="user-{user.id}-abs" class="text-sm">{t('users.abs.label')}</label>
	<select
		id="user-{user.id}-abs"
		{value}
		onchange={pick}
		disabled={busy}
		class="w-full min-w-0 rounded-md border border-border bg-surface px-2 py-1 text-sm"
	>
		<option value="auto">{autoText}</option>
		<option value="none">{t('users.abs.none')}</option>
		{#if user.abs_link_manual && user.abs_user_id && !accounts.some((account) => account.id === user.abs_user_id)}
			<option value="id:{user.abs_user_id}">{user.abs_username ?? user.abs_user_id}</option>
		{/if}
		{#each accounts as account (account.id)}
			<option
				value="id:{account.id}"
				disabled={account.linked_login !== null && account.linked_login !== user.login}
			>
				{accountText(account)}
			</option>
		{/each}
	</select>
	<p class="text-sm" aria-live="polite">
		{#if problem}
			<span class="text-danger" role="alert">{problem}</span>
		{:else if saved}
			<span class="text-ok">{t('users.abs.saved')}</span>
		{/if}
	</p>
</div>
