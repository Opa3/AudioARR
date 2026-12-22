<script lang="ts">
	import { isAdmin, type UserInfo } from '#lib/api/auth.ts';
	import { i18n, localeNames, locales, t, type MessageKey } from '#lib/i18n/index.svelte.ts';
	import PaletteChoice from '#lib/components/PaletteChoice.svelte';
	import { palette, theme, themes } from '#lib/theme.svelte.ts';
	import { ChevronsUpDown, GraduationCap, LogOut } from '@lucide/svelte';

	/**
	 * The account at the edge of the admin frame: who is logged in, and behind it language,
	 * look, the introduction and the logout. `compact` shows the avatar only (top bar on narrow
	 * screens) and opens downwards; the row in the side navigation opens upwards.
	 */
	let {
		user,
		compact = false,
		onsignout,
		ontour
	}: {
		user: UserInfo;
		compact?: boolean;
		onsignout: () => void;
		ontour: () => void;
	} = $props();

	let open = $state(false);
	let root = $state<HTMLDivElement | null>(null);
	const menuId = $props.id();
	const paletteLabelId = `${menuId}-palette`;

	const builtin: Record<string, MessageKey> = {
		approver: 'role.builtin.approver',
		trusted: 'role.builtin.trusted',
		user: 'role.builtin.user',
		guest: 'role.builtin.guest'
	};
	const role = $derived(
		isAdmin(user)
			? t('users.role.admin')
			: user.role_id && builtin[user.role_id]
				? t(builtin[user.role_id])
				: null
	);
	const label = $derived(
		role
			? t('admin.account.label', { name: user.name, role })
			: t('admin.account.labelPlain', { name: user.name })
	);

	function away(event: MouseEvent): void {
		if (open && root && !root.contains(event.target as Node)) open = false;
	}

	function keys(event: KeyboardEvent): void {
		if (open && event.key === 'Escape') open = false;
	}

	const choice =
		'flex-1 rounded-[5px] px-2 py-1 text-[0.8125rem] font-semibold text-fg-muted hover:text-fg aria-pressed:bg-surface-hover aria-pressed:text-fg';
	const action =
		'flex h-9 w-full items-center gap-2.5 rounded-md px-2.5 text-sm font-semibold text-fg-muted hover:bg-surface-hover hover:text-fg';
</script>

<svelte:window onclick={away} onkeydown={keys} />

<div bind:this={root} class="relative">
	<button
		type="button"
		onclick={() => (open = !open)}
		aria-expanded={open}
		aria-controls={menuId}
		aria-label={label}
		title={compact ? label : undefined}
		data-tour="tour-restart"
		class={compact
			? 'grid size-11 place-items-center rounded-full'
			: 'flex w-full items-center gap-2.5 rounded-md p-2.5 text-left hover:bg-surface-hover'}
	>
		<span
			class={[
				'grid shrink-0 place-items-center rounded-full bg-avatar font-bold text-avatar-fg uppercase',
				compact ? 'size-9 text-sm' : 'size-8 text-[0.84375rem]'
			]}
			aria-hidden="true">{user.name.slice(0, 1)}</span
		>
		{#if !compact}
			<span class="grid min-w-0 flex-1 leading-tight">
				<span class="truncate text-sm font-semibold text-fg">{user.name}</span>
				{#if role}<span class="truncate text-[0.78125rem] text-fg-muted">{role}</span>{/if}
			</span>
			<ChevronsUpDown class="size-4 shrink-0 text-fg-faint" aria-hidden="true" />
		{/if}
	</button>

	{#if open}
		<div
			id={menuId}
			class={[
				'absolute z-30 grid gap-3 rounded-lg border border-border bg-surface-raised p-3 shadow-lg',
				compact ? 'top-full right-0 mt-1.5 w-60' : 'inset-x-0 bottom-full mb-1.5'
			]}
		>
			{#if compact}
				<div class="grid leading-tight">
					<span class="truncate text-sm font-semibold">{user.name}</span>
					{#if role}<span class="truncate text-[0.78125rem] text-fg-muted">{role}</span>{/if}
				</div>
			{/if}
			<div class="grid gap-1.5">
				<span class="text-xs font-semibold text-fg-faint">{t('language.label')}</span>
				<div
					class="flex gap-0.5 rounded-md border border-border p-0.5"
					role="group"
					aria-label={t('language.label')}
				>
					{#each locales as locale (locale)}
						<button
							type="button"
							aria-pressed={i18n.locale === locale}
							onclick={() => (i18n.locale = locale)}
							class={choice}
						>
							{localeNames[locale]}
						</button>
					{/each}
				</div>
			</div>
			<div class="grid gap-1.5">
				<span class="text-xs font-semibold text-fg-faint">{t('theme.label')}</span>
				<div
					class="flex gap-0.5 rounded-md border border-border p-0.5"
					role="group"
					aria-label={t('theme.label')}
				>
					{#each themes as option (option)}
						<button
							type="button"
							aria-pressed={theme.current === option}
							onclick={() => (theme.current = option)}
							class={choice}
						>
							{t(`theme.short.${option}`)}
						</button>
					{/each}
				</div>
			</div>
			<div class="grid gap-1.5">
				<span id={paletteLabelId} class="text-xs font-semibold text-fg-faint">
					{t('palette.label')}
				</span>
				<PaletteChoice
					variant="chips"
					labelledby={paletteLabelId}
					value={palette.current}
					onchange={(choice) => (palette.current = choice)}
				/>
			</div>
			<div class="grid gap-0.5 border-t border-border pt-2">
				<button
					type="button"
					onclick={() => {
						open = false;
						ontour();
					}}
					class={action}
				>
					<GraduationCap class="size-[1.125rem] shrink-0" aria-hidden="true" />
					{t('tour.label')}
				</button>
				<button
					type="button"
					onclick={() => {
						open = false;
						onsignout();
					}}
					class={action}
				>
					<LogOut class="size-[1.125rem] shrink-0" aria-hidden="true" />
					{t('auth.logout')}
				</button>
			</div>
		</div>
	{/if}
</div>
