<script lang="ts">
	import { PERMISSIONS, type Permission } from '#lib/api/auth.ts';
	import type { Language } from '#lib/api/catalog.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import {
		linkAbsAccounts,
		listAbsAccounts,
		listUsers,
		updateUser,
		type AbsAccount,
		type FallbackChoice,
		type PortalUser,
		type UserChanges
	} from '#lib/api/users.ts';
	import { formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { permissionHelp, permissionLabel, roleLabel } from '#lib/roles.ts';
	import { onMount } from 'svelte';
	import AbsLink from './AbsLink.svelte';
	import HermesPerson from './HermesPerson.svelte';

	/** `''`: as the role, `'allow'` / `'deny'`: granted or taken away for this user (AP-180). */
	type Override = '' | 'allow' | 'deny';

	/** What the form of one user holds. Empty number fields and `''` mean "default". */
	interface Draft {
		max_open_wishes: number | null;
		max_wishes_per_week: number | null;
		default_language: Language | '';
		fallback_language: FallbackChoice | '';
		overrides: Partial<Record<Permission, Override>>;
	}

	const OVERRIDABLE = PERMISSIONS.filter((permission) => permission !== 'admin');

	function overridesOf(user: PortalUser): Partial<Record<Permission, Override>> {
		const given = user.permission_overrides ?? (user.skip_approval ? { auto_approve: true } : {});
		return Object.fromEntries(
			OVERRIDABLE.map((permission) => {
				const value = given[permission];
				return [permission, value === undefined ? '' : value ? 'allow' : 'deny'];
			})
		);
	}

	function overridesFrom(draft: Draft): Partial<Record<Permission, boolean>> {
		const result: Partial<Record<Permission, boolean>> = {};
		for (const permission of OVERRIDABLE) {
			const value = draft.overrides[permission];
			if (value) result[permission] = value === 'allow';
		}
		return result;
	}

	function overrideCount(draft: Draft): number {
		return OVERRIDABLE.filter((permission) => draft.overrides[permission]).length;
	}

	function sameOverrides(user: PortalUser, draft: Draft): boolean {
		const before = overridesOf(user);
		return OVERRIDABLE.every((permission) => before[permission] === draft.overrides[permission]);
	}

	let users = $state<PortalUser[] | null>(null);
	let loadProblem = $state<string | null>(null);
	let drafts = $state<Record<number, Draft>>({});
	let saving = $state<number | null>(null);
	let problems = $state<Record<number, string>>({});
	let saved = $state<number | null>(null);

	function draftOf(user: PortalUser): Draft {
		return {
			max_open_wishes: user.max_open_wishes,
			max_wishes_per_week: user.max_wishes_per_week,
			default_language: user.default_language ?? '',
			fallback_language: user.fallback_language ?? '',
			overrides: overridesOf(user)
		};
	}

	/** An emptied number input yields `null` or `undefined` depending on the browser. */
	function limit(value: number | null | undefined): number | null {
		return typeof value === 'number' && Number.isFinite(value) ? value : null;
	}

	function changesOf(user: PortalUser, draft: Draft): UserChanges {
		const changes: UserChanges = {};
		const open = limit(draft.max_open_wishes);
		const week = limit(draft.max_wishes_per_week);
		const language = draft.default_language === '' ? null : draft.default_language;
		const fallbackLanguage = draft.fallback_language === '' ? null : draft.fallback_language;
		if (open !== user.max_open_wishes) changes.max_open_wishes = open;
		if (week !== user.max_wishes_per_week) changes.max_wishes_per_week = week;
		if (language !== user.default_language) changes.default_language = language;
		if (fallbackLanguage !== (user.fallback_language ?? null)) {
			changes.fallback_language = fallbackLanguage;
		}
		if (!sameOverrides(user, draft)) changes.permission_overrides = overridesFrom(draft);
		return changes;
	}

	function dirty(user: PortalUser): boolean {
		const draft = drafts[user.id];
		return draft !== undefined && Object.keys(changesOf(user, draft)).length > 0;
	}

	async function load(): Promise<void> {
		try {
			users = await listUsers();
			drafts = Object.fromEntries(users.map((user) => [user.id, draftOf(user)]));
			loadProblem = null;
		} catch (cause) {
			loadProblem = problemOf(cause).message ?? t('error.network');
		}
	}

	// Audiobookshelf accounts (AP-173). `configured` is false while Audiobookshelf is not set up:
	// then nothing about it shows.
	let accounts = $state<AbsAccount[] | null>(null);
	let absConfigured = $state(false);
	let absProblem = $state<string | null>(null);
	let syncing = $state(false);
	let synced = $state<string | null>(null);

	async function loadAccounts(): Promise<void> {
		try {
			accounts = await listAbsAccounts();
			absConfigured = true;
			absProblem = null;
		} catch (cause) {
			const problem = problemOf(cause);
			accounts = null;
			absConfigured = problem.status !== 409 && problem.status !== 403;
			absProblem = absConfigured ? (problem.message ?? t('error.network')) : null;
		}
	}

	onMount(() => {
		void load();
		void loadAccounts();
	});

	async function sync(): Promise<void> {
		syncing = true;
		synced = null;
		absProblem = null;
		try {
			const run = await linkAbsAccounts();
			synced = t('users.abs.synced', {
				accounts: run.accounts,
				linked: run.linked.length,
				unlinked: run.unlinked.length
			});
			await Promise.all([load(), loadAccounts()]);
		} catch (cause) {
			absProblem = problemOf(cause).message ?? t('error.network');
		} finally {
			syncing = false;
		}
	}

	function changed(updated: PortalUser): void {
		if (!users) return;
		const index = users.findIndex((item) => item.id === updated.id);
		if (index >= 0) users[index] = updated;
	}

	function linked(updated: PortalUser): void {
		changed(updated);
		void loadAccounts();
	}

	async function save(event: SubmitEvent, user: PortalUser): Promise<void> {
		event.preventDefault();
		const draft = drafts[user.id];
		if (!draft || !users) return;
		saving = user.id;
		saved = null;
		delete problems[user.id];
		try {
			const updated = await updateUser(user.id, changesOf(user, draft));
			const index = users.findIndex((item) => item.id === user.id);
			if (index >= 0) users[index] = updated;
			drafts[user.id] = draftOf(updated);
			saved = user.id;
		} catch (cause) {
			problems[user.id] = problemOf(cause).message ?? t('error.network');
		} finally {
			saving = null;
		}
	}

	/** Placeholder of an own limit: what applies while it is empty. */
	function fallback(value: number | null): string {
		return t('users.defaultValue', { value: value ?? t('settings.noLimit') });
	}

	const inputClass = 'w-full rounded-md border border-border bg-surface px-2 py-1 text-sm';
</script>

<section class="rounded-lg border border-border bg-surface-raised" aria-labelledby="users-title">
	<header class="grid gap-2 border-b border-border px-4 py-3">
		<div>
			<h2 id="users-title" class="font-semibold">{t('users.title')}</h2>
			<p class="mt-0.5 text-sm text-fg-muted">{t('users.pageDescription')}</p>
		</div>
		{#if absConfigured}
			<div class="flex flex-wrap items-center gap-x-3 gap-y-1">
				<button
					type="button"
					onclick={sync}
					disabled={syncing}
					class="rounded-md border border-border px-3 py-1 text-sm hover:bg-surface-sunken disabled:opacity-50"
				>
					{syncing ? t('users.abs.syncing') : t('users.abs.sync')}
				</button>
				<p class="text-sm" aria-live="polite">
					{#if absProblem}
						<span class="text-danger" role="alert">{absProblem}</span>
					{:else if synced}
						<span class="text-ok">{synced}</span>
					{/if}
				</p>
			</div>
			<p class="text-sm text-fg-muted">{t('users.abs.help')}</p>
		{/if}
	</header>

	{#if loadProblem}
		<div class="grid justify-items-start gap-3 px-4 py-6" role="alert">
			<p class="text-danger">{loadProblem}</p>
			<button
				type="button"
				onclick={load}
				class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg"
			>
				{t('common.retry')}
			</button>
		</div>
	{:else if users === null}
		<p class="px-4 py-6 text-fg-muted">{t('common.loading')}</p>
	{:else if users.length === 0}
		<p class="px-4 py-6 text-fg-muted">{t('users.empty')}</p>
	{:else}
		<ul class="uw-rows divide-y divide-border">
			{#each users as user (user.id)}
				{@const draft = drafts[user.id]}
				<li class="grid gap-3 px-4 py-3">
					<div class="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
						<span class="font-medium">{user.login}</span>
						<span
							class={[
								'rounded px-1.5 text-xs',
								user.role === 'admin' ? 'bg-accent-soft text-fg' : 'bg-surface-sunken text-fg-muted'
							]}
						>
							{user.role_id
								? roleLabel(user.role_id, user.role_name)
								: t(user.role === 'admin' ? 'users.role.admin' : 'users.role.user')}
						</span>
						{#if user.display_name && user.display_name !== user.login}
							<span class="text-sm">{user.display_name}</span>
						{/if}
						{#if user.email}<span class="text-sm text-fg-muted">{user.email}</span>{/if}
						{#if user.last_login_at}
							<span class="text-sm text-fg-muted">
								{t('users.lastLogin', { when: formatRelative(user.last_login_at, i18n.locale) })}
							</span>
						{/if}
					</div>
					<p class="text-sm text-fg-muted">
						{t('users.usage', {
							open:
								user.limits.max_open_wishes === null
									? user.usage.open_wishes
									: `${user.usage.open_wishes}/${user.limits.max_open_wishes}`,
							week:
								user.limits.max_wishes_per_week === null
									? user.usage.wishes_this_week
									: `${user.usage.wishes_this_week}/${user.limits.max_wishes_per_week}`
						})}
					</p>
					{#if absConfigured && accounts}
						<div class="sm:max-w-md">
							<AbsLink {user} {accounts} onchange={linked} />
						</div>
					{:else if absConfigured}
						<p class="text-sm text-fg-muted">
							{user.abs_username
								? t('users.abs.current', { name: user.abs_username })
								: t('users.abs.currentNone')}
						</p>
					{/if}
					<HermesPerson {user} onchange={changed} />
					{#if user.role === 'admin'}
						<p class="text-sm text-fg-muted">{t('users.adminNoLimits')}</p>
					{:else if draft}
						<form novalidate onsubmit={(event) => save(event, user)} class="grid gap-3">
							<div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
								<div class="grid content-start gap-1">
									<label for="user-{user.id}-open" class="text-sm">{t('users.maxOpenWishes')}</label
									>
									<input
										id="user-{user.id}-open"
										type="number"
										min="1"
										max="10000"
										bind:value={draft.max_open_wishes}
										placeholder={fallback(user.limits.max_open_wishes)}
										class={inputClass}
									/>
								</div>
								<div class="grid content-start gap-1">
									<label for="user-{user.id}-week" class="text-sm">
										{t('users.maxWishesPerWeek')}
									</label>
									<input
										id="user-{user.id}-week"
										type="number"
										min="1"
										max="10000"
										bind:value={draft.max_wishes_per_week}
										placeholder={fallback(user.limits.max_wishes_per_week)}
										class={inputClass}
									/>
								</div>
								<div class="grid content-start gap-1">
									<label for="user-{user.id}-language" class="text-sm">{t('users.language')}</label>
									<select
										id="user-{user.id}-language"
										bind:value={draft.default_language}
										class={inputClass}
									>
										<option value="">{t('users.default')}</option>
										<option value="de">{t('settings.language.de')}</option>
										<option value="en">{t('settings.language.en')}</option>
									</select>
								</div>
								<div class="grid content-start gap-1">
									<label for="user-{user.id}-fallback" class="text-sm">
										{t('users.fallbackLanguage')}
									</label>
									<select
										id="user-{user.id}-fallback"
										bind:value={draft.fallback_language}
										class={inputClass}
									>
										<option value="">{t('users.default')}</option>
										<option value="none">{t('settings.general.fallbackNone')}</option>
										<option value="de">{t('settings.language.de')}</option>
										<option value="en">{t('settings.language.en')}</option>
									</select>
								</div>
							</div>
							<details class="grid gap-2" open={overrideCount(draft) > 0}>
								<summary class="cursor-pointer text-sm font-medium">
									{t('users.permissions')}
									{#if overrideCount(draft) > 0}
										<span class="font-normal text-fg-muted">
											({t('users.overridden', { count: overrideCount(draft) })})
										</span>
									{/if}
								</summary>
								<p class="mt-2 text-sm text-fg-muted">{t('users.permissionsHelp')}</p>
								<div class="mt-2 grid gap-2 sm:grid-cols-2">
									{#each OVERRIDABLE as permission (permission)}
										{@const held = user.permissions?.includes(permission) ?? false}
										<div class="grid content-start gap-1">
											<label for="user-{user.id}-{permission}" class="text-sm">
												{permissionLabel(permission)}
												<span class={held ? 'text-ok' : 'text-fg-muted'}>
													({held ? t('users.override.allow') : t('users.override.deny')})
												</span>
											</label>
											<select
												id="user-{user.id}-{permission}"
												bind:value={draft.overrides[permission]}
												title={permissionHelp(permission)}
												class={inputClass}
											>
												<option value="">{t('users.override.role')}</option>
												<option value="allow">{t('users.override.allow')}</option>
												<option value="deny">{t('users.override.deny')}</option>
											</select>
										</div>
									{/each}
								</div>
							</details>
							<div class="flex flex-wrap items-center gap-2">
								<button
									type="submit"
									disabled={!dirty(user) || saving === user.id}
									class="rounded-md bg-accent px-3 py-1 text-sm font-medium text-accent-fg disabled:opacity-50"
								>
									{saving === user.id ? t('settings.saving') : t('settings.save')}
								</button>
								<p class="text-sm" aria-live="polite">
									{#if problems[user.id]}
										<span class="text-danger">{problems[user.id]}</span>
									{:else if saved === user.id && !dirty(user)}
										<span class="text-ok">{t('settings.saved')}</span>
									{/if}
								</p>
							</div>
						</form>
					{/if}
				</li>
			{/each}
		</ul>
	{/if}
</section>
