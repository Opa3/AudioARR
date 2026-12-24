<script lang="ts">
	import { problemOf } from '#lib/api/problems.ts';
	import {
		updateUser,
		type HermesAccess,
		type PortalUser,
		type UserChanges
	} from '#lib/api/users.ts';
	import { t, type MessageKey } from '#lib/i18n/index.svelte.ts';

	/**
	 * Who one person is in the chat of the agent (Hermes), and what it does for them
	 * (docs/hermes.md, "Wer schreibt"). Only used while the agent tells people apart.
	 */
	let { user, onchange }: { user: PortalUser; onchange: (user: PortalUser) => void } = $props();

	const LEVELS: readonly HermesAccess[] = ['none', 'request', 'admin'];
	const label: Record<HermesAccess, MessageKey> = {
		none: 'users.hermes.none',
		request: 'users.hermes.request',
		admin: 'users.hermes.admin'
	};
	const help: Record<HermesAccess, MessageKey> = {
		none: 'users.hermes.noneHelp',
		request: 'users.hermes.requestHelp',
		admin: 'users.hermes.adminHelp'
	};

	const storedName = $derived(user.chat_name ?? '');
	const storedAccess = $derived(user.hermes_access ?? 'none');
	// What is typed until it is saved; the saved values come back with `user`.
	let name = $derived(storedName);
	let access = $derived(storedAccess);

	let saving = $state(false);
	let saved = $state(false);
	let problem = $state<string | null>(null);

	const dirty = $derived(name.trim() !== storedName || access !== storedAccess);

	async function save(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		const changes: UserChanges = {};
		if (name.trim() !== storedName) changes.chat_name = name.trim() || null;
		if (access !== storedAccess) changes.hermes_access = access;
		saving = true;
		saved = false;
		problem = null;
		try {
			onchange(await updateUser(user.id, changes));
			saved = true;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			saving = false;
		}
	}

	const inputClass = 'w-full min-w-0 rounded-md border border-border bg-surface px-2 py-1 text-sm';
</script>

<details>
	<summary class="cursor-pointer text-sm font-medium">
		{t('users.hermes.title')}
		<span class="font-normal text-fg-muted">({t(label[storedAccess])})</span>
	</summary>
	<form novalidate onsubmit={save} class="mt-2 grid gap-3">
		<div class="grid gap-3 sm:grid-cols-2 lg:max-w-2xl">
			<div class="grid content-start gap-1">
				<label for="user-{user.id}-chat" class="text-sm">{t('users.hermes.chatName')}</label>
				<input
					id="user-{user.id}-chat"
					type="text"
					maxlength="255"
					autocomplete="off"
					autocapitalize="none"
					spellcheck="false"
					bind:value={name}
					placeholder="@alex:example.org"
					aria-describedby="user-{user.id}-chat-help"
					class={inputClass}
				/>
				<p id="user-{user.id}-chat-help" class="text-sm text-fg-muted">
					{t('users.hermes.chatNameHelp')}
				</p>
			</div>
			<div class="grid content-start gap-1">
				<label for="user-{user.id}-hermes" class="text-sm">{t('users.hermes.access')}</label>
				<select
					id="user-{user.id}-hermes"
					bind:value={access}
					aria-describedby="user-{user.id}-hermes-help"
					class={inputClass}
				>
					{#each LEVELS as level (level)}
						<option value={level}>{t(label[level])}</option>
					{/each}
				</select>
				<p id="user-{user.id}-hermes-help" class="text-sm text-fg-muted">
					{t(access !== 'none' && !name.trim() ? 'users.hermes.needsName' : help[access])}
				</p>
			</div>
		</div>
		<p class="text-sm text-fg-muted">{t('users.hermes.off')}</p>
		<div class="flex flex-wrap items-center gap-2">
			<button
				type="submit"
				disabled={!dirty || saving}
				class="rounded-md bg-accent px-3 py-1 text-sm font-medium text-accent-fg disabled:opacity-50"
			>
				{saving ? t('settings.saving') : t('settings.save')}
			</button>
			<p class="text-sm" aria-live="polite">
				{#if problem}
					<span class="text-danger" role="alert">{problem}</span>
				{:else if saved && !dirty}
					<span class="text-ok">{t('settings.saved')}</span>
				{/if}
			</p>
		</div>
	</form>
</details>
