<script lang="ts">
	import type { Permission } from '#lib/api/auth.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import {
		getRoles,
		roleIdFor,
		saveRoles,
		type RoleDef,
		type RoleMapping,
		type RolesView
	} from '#lib/api/roles.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { permissionHelp, permissionLabel, roleLabel } from '#lib/roles.ts';
	import { ArrowDown, ArrowUp, Plus, Trash2 } from '@lucide/svelte';
	import { onMount } from 'svelte';

	/** Roles, their permissions and where Keycloak accounts get them (AP-180). */
	let view = $state<RolesView | null>(null);
	let roles = $state<RoleDef[]>([]);
	let mappings = $state<RoleMapping[]>([]);
	let defaultRole = $state<string>('');
	let newName = $state('');
	let loadProblem = $state<string | null>(null);
	let problem = $state<string | null>(null);
	let saving = $state(false);
	let saved = $state(false);

	const ADMIN_AREA: readonly Permission[] = ['manage_requests', 'manage_issues', 'manage_users'];

	function apply(next: RolesView): void {
		view = next;
		roles = next.roles.map((role) => ({ ...role, permissions: [...role.permissions] }));
		mappings = next.mappings.map((mapping) => ({ ...mapping }));
		defaultRole = next.default_role ?? '';
	}

	async function load(): Promise<void> {
		try {
			apply(await getRoles());
			loadProblem = null;
		} catch (cause) {
			loadProblem = problemOf(cause).message ?? t('error.network');
		}
	}

	onMount(load);

	const editable = $derived(view?.permissions.filter((permission) => permission !== 'admin') ?? []);

	const dirty = $derived.by(() => {
		if (!view) return false;
		if (!view.configured) return true;
		const now = JSON.stringify([roles, mappings, defaultRole || null]);
		return now !== JSON.stringify([view.roles, view.mappings, view.default_role]);
	});

	function toggle(role: RoleDef, permission: Permission, on: boolean): void {
		role.permissions = editable.filter((item) =>
			item === permission ? on : role.permissions.includes(item)
		);
		saved = false;
	}

	function addRole(): void {
		const name = newName.trim();
		if (!name) return;
		const id = roleIdFor(
			name,
			roles.map((role) => role.id)
		);
		roles.push({ id, name, builtin: false, permissions: ['request', 'request_series'] });
		newName = '';
		saved = false;
	}

	function removeRole(id: string): void {
		roles = roles.filter((role) => role.id !== id);
		mappings = mappings.filter((mapping) => mapping.role !== id);
		if (defaultRole === id) defaultRole = '';
		saved = false;
	}

	function addMapping(): void {
		mappings.push({ source: 'group', value: '', role: 'user' });
		saved = false;
	}

	function move(index: number, by: -1 | 1): void {
		const target = index + by;
		if (target < 0 || target >= mappings.length) return;
		const next = [...mappings];
		[next[index], next[target]] = [next[target], next[index]];
		mappings = next;
		saved = false;
	}

	function removeMapping(index: number): void {
		mappings = mappings.filter((_, position) => position !== index);
		saved = false;
	}

	async function save(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		saving = true;
		problem = null;
		try {
			apply(
				await saveRoles({
					roles: roles.map(({ id, name, permissions }) => ({ id, name, permissions })),
					mappings: mappings
						.map((mapping) => ({ ...mapping, value: mapping.value.trim() }))
						.filter((mapping) => mapping.value),
					default_role: defaultRole || null
				})
			);
			saved = true;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			saving = false;
		}
	}

	const inputClass = 'rounded-md border border-border bg-surface px-2 py-1 text-sm';
	const iconButton =
		'rounded-md p-1 text-fg-muted hover:bg-surface-sunken hover:text-fg disabled:opacity-40';
</script>

{#if loadProblem}
	<div class="grid justify-items-start gap-3" role="alert">
		<p class="text-danger">{loadProblem}</p>
		<button
			type="button"
			onclick={load}
			class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg"
		>
			{t('common.retry')}
		</button>
	</div>
{:else if view === null}
	<p class="text-fg-muted">{t('common.loading')}</p>
{:else}
	<form novalidate onsubmit={save} class="grid gap-6">
		<p class="text-sm text-fg-muted">{t('roles.description')}</p>
		{#if !view.configured}
			<p class="rounded-md border border-border bg-surface-sunken px-3 py-2 text-sm" role="note">
				{t('roles.notConfigured')}
			</p>
		{/if}

		<section
			class="rounded-lg border border-border bg-surface-raised"
			aria-labelledby="roles-list-title"
		>
			<header class="border-b border-border px-4 py-3">
				<h2 id="roles-list-title" class="font-semibold">{t('roles.list')}</h2>
			</header>
			<ul class="divide-y divide-border">
				{#each roles as role (role.id)}
					{@const adminArea = role.permissions.some((item) => ADMIN_AREA.includes(item))}
					<li class="grid gap-3 px-4 py-3">
						<div class="flex flex-wrap items-center gap-2">
							{#if role.builtin}
								<span class="font-medium">{roleLabel(role.id, role.name)}</span>
								<span class="rounded bg-surface-sunken px-1.5 text-xs text-fg-muted">
									{t('roles.builtin')}
								</span>
							{:else}
								<label class="sr-only" for="role-{role.id}-name">{t('roles.name')}</label>
								<input
									id="role-{role.id}-name"
									bind:value={role.name}
									maxlength="64"
									class={[inputClass, 'font-medium']}
								/>
							{/if}
							{#if role.id !== 'admin'}
								<span class="text-xs text-fg-muted">
									{t(adminArea ? 'roles.area.admin' : 'roles.area.app')}
								</span>
							{/if}
							{#if !role.builtin}
								<button
									type="button"
									onclick={() => removeRole(role.id)}
									class={[iconButton, 'ml-auto']}
									aria-label={t('roles.remove')}
									title={t('roles.remove')}
								>
									<Trash2 class="size-4" aria-hidden="true" />
								</button>
							{/if}
						</div>
						{#if role.id === 'admin'}
							<p class="text-sm text-fg-muted">{t('roles.adminAll')}</p>
						{:else}
							<div class="grid gap-x-4 gap-y-1.5 sm:grid-cols-2">
								{#each editable as permission (permission)}
									<label class="flex items-start gap-2 text-sm" title={permissionHelp(permission)}>
										<input
											type="checkbox"
											checked={role.permissions.includes(permission)}
											onchange={(event) => toggle(role, permission, event.currentTarget.checked)}
											class="mt-0.5 size-4 accent-accent"
										/>
										<span>{permissionLabel(permission)}</span>
									</label>
								{/each}
							</div>
						{/if}
					</li>
				{/each}
			</ul>
			<div class="flex flex-wrap items-end gap-2 border-t border-border px-4 py-3">
				<div class="grid gap-1">
					<label for="role-new" class="text-sm">{t('roles.newName')}</label>
					<input
						id="role-new"
						bind:value={newName}
						maxlength="64"
						class={inputClass}
						onkeydown={(event) => {
							if (event.key === 'Enter') {
								event.preventDefault();
								addRole();
							}
						}}
					/>
				</div>
				<button
					type="button"
					onclick={addRole}
					disabled={!newName.trim()}
					class="inline-flex items-center gap-1 rounded-md border border-border px-3 py-1 text-sm disabled:opacity-50"
				>
					<Plus class="size-4" aria-hidden="true" />
					{t('roles.add')}
				</button>
			</div>
		</section>

		<section
			class="rounded-lg border border-border bg-surface-raised"
			aria-labelledby="roles-mappings-title"
		>
			<header class="border-b border-border px-4 py-3">
				<h2 id="roles-mappings-title" class="font-semibold">{t('roles.mappings')}</h2>
				<p class="mt-0.5 text-sm text-fg-muted">{t('roles.mappingsHelp')}</p>
			</header>
			<div class="grid gap-3 px-4 py-3">
				{#if mappings.length === 0}
					<p class="text-sm text-fg-muted">{t('roles.noMappings')}</p>
				{/if}
				{#each mappings as mapping, index (index)}
					<div class="flex flex-wrap items-end gap-2">
						<div class="grid gap-1">
							<label for="mapping-{index}-source" class="text-xs text-fg-muted">
								{t('roles.source')}
							</label>
							<select id="mapping-{index}-source" bind:value={mapping.source} class={inputClass}>
								<option value="group">{t('roles.source.group')}</option>
								<option value="role">{t('roles.source.role')}</option>
							</select>
						</div>
						<div class="grid min-w-40 flex-1 gap-1">
							<label for="mapping-{index}-value" class="text-xs text-fg-muted">
								{t('roles.value')}
							</label>
							<input
								id="mapping-{index}-value"
								bind:value={mapping.value}
								maxlength="255"
								class={inputClass}
							/>
						</div>
						<div class="grid gap-1">
							<label for="mapping-{index}-role" class="text-xs text-fg-muted">
								{t('roles.role')}
							</label>
							<select id="mapping-{index}-role" bind:value={mapping.role} class={inputClass}>
								{#each roles as role (role.id)}
									<option value={role.id}>{roleLabel(role.id, role.name)}</option>
								{/each}
							</select>
						</div>
						<div class="flex gap-1">
							<button
								type="button"
								onclick={() => move(index, -1)}
								disabled={index === 0}
								class={iconButton}
								aria-label={t('roles.moveUp')}
								title={t('roles.moveUp')}
							>
								<ArrowUp class="size-4" aria-hidden="true" />
							</button>
							<button
								type="button"
								onclick={() => move(index, 1)}
								disabled={index === mappings.length - 1}
								class={iconButton}
								aria-label={t('roles.moveDown')}
								title={t('roles.moveDown')}
							>
								<ArrowDown class="size-4" aria-hidden="true" />
							</button>
							<button
								type="button"
								onclick={() => removeMapping(index)}
								class={iconButton}
								aria-label={t('roles.removeMapping')}
								title={t('roles.removeMapping')}
							>
								<Trash2 class="size-4" aria-hidden="true" />
							</button>
						</div>
					</div>
				{/each}
				<div>
					<button
						type="button"
						onclick={addMapping}
						class="inline-flex items-center gap-1 rounded-md border border-border px-3 py-1 text-sm"
					>
						<Plus class="size-4" aria-hidden="true" />
						{t('roles.addMapping')}
					</button>
				</div>
				<div class="grid max-w-sm gap-1 border-t border-border pt-3">
					<label for="roles-default" class="text-sm font-medium">{t('roles.defaultRole')}</label>
					<select id="roles-default" bind:value={defaultRole} class={inputClass}>
						<option value="">{t('roles.noAccess')}</option>
						{#each roles as role (role.id)}
							<option value={role.id}>{roleLabel(role.id, role.name)}</option>
						{/each}
					</select>
					<p class="text-sm text-fg-muted">{t('roles.defaultRoleHelp')}</p>
				</div>
			</div>
		</section>

		<div class="flex flex-wrap items-center gap-3">
			<button
				type="submit"
				disabled={!dirty || saving}
				class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50"
			>
				{saving ? t('settings.saving') : t('settings.save')}
			</button>
			<p class="text-sm" aria-live="polite">
				{#if problem}
					<span class="text-danger">{problem}</span>
				{:else if saved && !dirty}
					<span class="text-ok">{t('settings.saved')}</span>
				{/if}
			</p>
		</div>
	</form>
{/if}
