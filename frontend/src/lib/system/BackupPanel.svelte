<script lang="ts">
	import { problemOf } from '#lib/api/problems.ts';
	import {
		backupUrl,
		cancelRestore,
		createBackup,
		deleteBackup,
		downloadPackage,
		isPackageFile,
		listBackups,
		MIN_PACKAGE_PASSWORD,
		restartNow,
		scheduleRestore,
		uploadBackup,
		waitUntilBack,
		type Backup
	} from '#lib/api/system.ts';
	import { formatBytes, formatDateTime, formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';

	let {
		pendingRestore = null,
		canRestart = false,
		onchange
	}: { pendingRestore?: string | null; canRestart?: boolean; onchange?: () => void } = $props();

	let backups = $state<Backup[] | null>(null);
	let problem = $state<string | null>(null);
	let busy = $state(false);
	/** Name and action of the backup that waits for a second click. */
	let confirming = $state<{ name: string; action: 'restore' | 'delete' } | null>(null);
	/** The form open below the header (UP-23). */
	let form = $state<'package' | 'upload' | null>(null);
	let password = $state('');
	let passwordRepeat = $state('');
	let file = $state<File | null>(null);
	let restoreAfterUpload = $state(true);
	let notice = $state<string | null>(null);
	/** `waiting`: AudioARR restarts and the page reloads once it is back. */
	let restarting = $state<'waiting' | 'timeout' | null>(null);

	function openForm(which: 'package' | 'upload'): void {
		form = form === which ? null : which;
		password = '';
		passwordRepeat = '';
		file = null;
		problem = null;
		notice = null;
	}

	async function waitForRestart(): Promise<void> {
		restarting = 'waiting';
		if (await waitUntilBack()) window.location.reload();
		else restarting = 'timeout';
	}

	async function restart(): Promise<void> {
		busy = true;
		try {
			await restartNow();
			void waitForRestart();
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	async function restoreAndRestart(name: string): Promise<void> {
		busy = true;
		try {
			const planned = await scheduleRestore(name, true);
			confirming = null;
			onchange?.();
			if (planned.restarting) void waitForRestart();
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	async function submitPackage(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		problem = null;
		notice = null;
		if (password !== passwordRepeat) {
			problem = t('system.backups.package.mismatch');
			return;
		}
		busy = true;
		try {
			const name = await downloadPackage(password);
			form = null;
			password = '';
			passwordRepeat = '';
			notice = t('system.backups.package.done', { name });
			onchange?.();
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
			await load();
		}
	}

	async function submitUpload(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		if (!file) return;
		problem = null;
		notice = null;
		busy = true;
		try {
			const backup = await uploadBackup(file, isPackageFile(file) ? password : null);
			form = null;
			password = '';
			file = null;
			if (canRestart && restoreAfterUpload) {
				await restoreAndRestart(backup.name);
			} else {
				notice = t('system.backups.upload.done', { name: backup.name });
				onchange?.();
			}
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
			await load();
		}
	}

	async function load(): Promise<void> {
		try {
			backups = await listBackups();
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	void load();

	async function run(action: () => Promise<unknown>): Promise<void> {
		busy = true;
		try {
			await action();
			problem = null;
			confirming = null;
			onchange?.();
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
			await load();
		}
	}

	function labelOf(backup: Backup): string {
		if (backup.label === 'daily') return t('system.backups.label.daily');
		if (backup.label === 'manual') return t('system.backups.label.manual');
		if (backup.label === 'before-restore') return t('system.backups.label.beforeRestore');
		if (backup.label === 'export') return t('system.backups.label.export');
		if (backup.label === 'uploaded') return t('system.backups.label.uploaded');
		if (backup.label.startsWith('before-'))
			return t('system.backups.label.beforeMigration', {
				revision: backup.label.slice('before-'.length)
			});
		return backup.label;
	}

	const inputClass =
		'w-full rounded-md border border-border bg-surface px-3 py-2 text-fg focus:border-accent focus:outline-none';
</script>

<section
	id="backups"
	class="scroll-mt-4 rounded-lg border border-border bg-surface-raised"
	aria-labelledby="backups-title"
>
	<header
		class="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3"
	>
		<div>
			<h2 id="backups-title" class="font-semibold">{t('system.backups')}</h2>
			<p class="mt-0.5 text-sm text-fg-muted">{t('system.backups.help')}</p>
		</div>
		<div class="flex flex-wrap gap-2">
			<button
				type="button"
				disabled={busy}
				onclick={() => run(createBackup)}
				class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50"
			>
				{t('system.backups.create')}
			</button>
			<button
				type="button"
				disabled={busy}
				aria-expanded={form === 'package'}
				aria-controls="backup-package"
				onclick={() => openForm('package')}
				class="rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken disabled:opacity-50"
			>
				{t('system.backups.package')}
			</button>
			<button
				type="button"
				disabled={busy}
				aria-expanded={form === 'upload'}
				aria-controls="backup-upload"
				onclick={() => openForm('upload')}
				class="rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken disabled:opacity-50"
			>
				{t('system.backups.upload')}
			</button>
		</div>
	</header>

	{#if restarting}
		<p
			class="border-b border-border bg-surface-sunken px-4 py-3 text-sm"
			class:text-danger={restarting === 'timeout'}
			role="status"
			aria-live="polite"
		>
			{restarting === 'waiting' ? t('system.restart.working') : t('system.restart.timeout')}
		</p>
	{/if}

	{#if form === 'package'}
		<form
			id="backup-package"
			class="grid gap-3 border-b border-border px-4 py-4 text-sm"
			onsubmit={submitPackage}
		>
			<div>
				<h3 class="font-semibold">{t('system.backups.package.title')}</h3>
				<p class="mt-0.5 text-fg-muted">{t('system.backups.package.help')}</p>
			</div>
			<div class="grid gap-3 sm:grid-cols-2">
				<label class="grid gap-1">
					{t('system.backups.package.password')}
					<input
						type="password"
						bind:value={password}
						required
						minlength={MIN_PACKAGE_PASSWORD}
						autocomplete="new-password"
						aria-describedby="package-password-rules"
						class={inputClass}
					/>
				</label>
				<label class="grid gap-1">
					{t('system.backups.package.passwordRepeat')}
					<input
						type="password"
						bind:value={passwordRepeat}
						required
						minlength={MIN_PACKAGE_PASSWORD}
						autocomplete="new-password"
						class={inputClass}
					/>
				</label>
			</div>
			<p id="package-password-rules" class="text-fg-muted">
				{t('system.backups.package.passwordRules', { count: MIN_PACKAGE_PASSWORD })}
			</p>
			<div class="flex flex-wrap items-center gap-2">
				<button
					type="submit"
					disabled={busy}
					class="rounded-md bg-accent px-3 py-1.5 font-medium text-accent-fg disabled:opacity-50"
				>
					{t('system.backups.package.submit')}
				</button>
				<button
					type="button"
					onclick={() => (form = null)}
					class="rounded-md px-3 py-1.5 text-fg-muted hover:bg-surface-sunken"
				>
					{t('system.backups.cancel')}
				</button>
				{#if busy}
					<span class="text-fg-muted" role="status">{t('system.backups.package.working')}</span>
				{/if}
			</div>
		</form>
	{:else if form === 'upload'}
		<form
			id="backup-upload"
			class="grid gap-3 border-b border-border px-4 py-4 text-sm"
			onsubmit={submitUpload}
		>
			<div>
				<h3 class="font-semibold">{t('system.backups.upload.title')}</h3>
				<p class="mt-0.5 text-fg-muted">{t('system.backups.upload.help')}</p>
			</div>
			<label class="grid gap-1">
				{t('system.backups.upload.file')}
				<input
					type="file"
					required
					accept=".audioarr,.tar"
					onchange={(event) => (file = event.currentTarget.files?.[0] ?? null)}
					class="text-sm file:mr-3 file:rounded-md file:border file:border-border file:bg-surface file:px-3 file:py-1.5 file:text-fg"
				/>
			</label>
			{#if isPackageFile(file)}
				<label class="grid gap-1 sm:max-w-xs">
					{t('system.backups.upload.password')}
					<input
						type="password"
						bind:value={password}
						required
						autocomplete="off"
						class={inputClass}
					/>
				</label>
			{/if}
			{#if canRestart}
				<label class="flex items-center gap-2">
					<input type="checkbox" bind:checked={restoreAfterUpload} />
					{t('system.backups.upload.restore')}
				</label>
			{/if}
			<div class="flex flex-wrap items-center gap-2">
				<button
					type="submit"
					disabled={busy || !file}
					class="rounded-md bg-accent px-3 py-1.5 font-medium text-accent-fg disabled:opacity-50"
				>
					{t('system.backups.upload.submit')}
				</button>
				<button
					type="button"
					onclick={() => (form = null)}
					class="rounded-md px-3 py-1.5 text-fg-muted hover:bg-surface-sunken"
				>
					{t('system.backups.cancel')}
				</button>
				{#if busy}
					<span class="text-fg-muted" role="status">{t('system.backups.upload.working')}</span>
				{/if}
			</div>
		</form>
	{/if}

	{#if notice}
		<p class="border-b border-border px-4 py-3 text-sm text-ok" role="status">{notice}</p>
	{/if}

	{#if pendingRestore}
		<div
			class="flex flex-wrap items-center gap-3 border-b border-border bg-surface-sunken px-4 py-3 text-sm"
			role="status"
		>
			<p class="flex-1 text-warn">
				{canRestart
					? t('system.backups.pendingRestart', { name: pendingRestore })
					: t('system.backups.pending', { name: pendingRestore })}
			</p>
			{#if canRestart}
				<button
					type="button"
					disabled={busy || restarting === 'waiting'}
					onclick={restart}
					class="rounded-md bg-accent px-3 py-1.5 font-medium text-accent-fg disabled:opacity-50"
				>
					{t('system.restart')}
				</button>
			{/if}
			<button
				type="button"
				disabled={busy}
				onclick={() => run(cancelRestore)}
				class="rounded-md border border-border px-3 py-1.5 hover:bg-surface disabled:opacity-50"
			>
				{t('system.backups.cancelRestore')}
			</button>
		</div>
	{/if}

	{#if problem}
		<p class="px-4 pt-3 text-sm text-danger" role="alert">{problem}</p>
	{/if}

	{#if backups === null && !problem}
		<p class="px-4 py-6 text-fg-muted">{t('common.loading')}</p>
	{:else if backups && backups.length === 0}
		<p class="px-4 py-6 text-fg-muted">{t('system.backups.empty')}</p>
	{:else if backups}
		<ul class="divide-y divide-border">
			{#each backups as backup (backup.name)}
				<li class="grid gap-1 px-4 py-2 text-sm">
					<div class="flex flex-wrap items-baseline gap-x-3 gap-y-1">
						<span class="font-medium">{labelOf(backup)}</span>
						<span class="text-fg-muted">
							{backup.kind === 'full'
								? t('system.backups.kind.full')
								: t('system.backups.kind.database')}
							· {formatBytes(backup.size, i18n.locale)}
							{#if backup.version}· {backup.version}{/if}
						</span>
						<time
							class="text-fg-muted"
							datetime={backup.created_at}
							title={formatDateTime(backup.created_at, i18n.locale)}
						>
							{formatRelative(backup.created_at, i18n.locale)}
						</time>
						<span class="ml-auto flex flex-wrap gap-2">
							<a
								href={backupUrl(backup.name)}
								download={backup.name}
								rel="external"
								class="rounded-md border border-border px-2 py-1 text-xs hover:bg-surface-sunken"
							>
								{t('system.backups.download')}
							</a>
							{#if confirming?.name === backup.name}
								{#if confirming.action === 'restore' && canRestart}
									<button
										type="button"
										disabled={busy}
										onclick={() => restoreAndRestart(backup.name)}
										class="rounded-md bg-danger px-2 py-1 text-xs font-medium text-accent-fg disabled:opacity-50"
									>
										{t('system.backups.restoreNow')}
									</button>
								{/if}
								<button
									type="button"
									disabled={busy}
									onclick={() =>
										run(() =>
											confirming?.action === 'restore'
												? scheduleRestore(backup.name)
												: deleteBackup(backup.name)
										)}
									class={[
										'rounded-md px-2 py-1 text-xs font-medium disabled:opacity-50',
										confirming.action === 'restore' && canRestart
											? 'border border-border hover:bg-surface-sunken'
											: 'bg-danger text-accent-fg'
									]}
								>
									{confirming.action === 'restore'
										? t('system.backups.restoreConfirm')
										: t('system.backups.deleteConfirm')}
								</button>
								<button
									type="button"
									onclick={() => (confirming = null)}
									class="rounded-md px-2 py-1 text-xs text-fg-muted hover:bg-surface-sunken"
								>
									{t('system.backups.keep')}
								</button>
							{:else}
								<button
									type="button"
									disabled={busy}
									onclick={() => (confirming = { name: backup.name, action: 'restore' })}
									class="rounded-md border border-border px-2 py-1 text-xs hover:bg-surface-sunken disabled:opacity-50"
								>
									{t('system.backups.restore')}
								</button>
								<button
									type="button"
									disabled={busy}
									onclick={() => (confirming = { name: backup.name, action: 'delete' })}
									class="rounded-md px-2 py-1 text-xs text-danger hover:bg-surface-sunken disabled:opacity-50"
								>
									{t('system.backups.delete')}
								</button>
							{/if}
						</span>
					</div>
					{#if confirming?.name === backup.name}
						<p class="text-xs text-warn">
							{confirming.action === 'restore'
								? canRestart
									? t('system.backups.restoreHintRestart')
									: t('system.backups.restoreHint')
								: backup.kind === 'full'
									? t('system.backups.deleteHint')
									: t('system.backups.deleteHintDatabase')}
						</p>
					{/if}
				</li>
			{/each}
		</ul>
	{/if}
</section>
