<script lang="ts">
	import { resolve } from '$app/paths';
	import {
		keepDuplicates,
		listDuplicates,
		resolveDuplicates,
		type DuplicateGroup,
		type DuplicateMember,
		type DuplicatesPage
	} from '#lib/api/duplicates.ts';
	import { listTrash, restoreItem, type TrashedItem } from '#lib/api/inventory.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import LanguageBadge from '#lib/components/LanguageBadge.svelte';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { durationParts, formatBytes, formatDate, formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import StatusBadge from '#lib/wishes/StatusBadge.svelte';
	import { ArrowLeft, CopyCheck, Headphones, Trash2, Undo2, X } from '@lucide/svelte';
	import { onMount } from 'svelte';

	const TRASH_FOLDER = '.audioarr-papierkorb';

	type View = 'open' | 'kept';
	/** What happened last, shown above the list; a folder in the trash can go straight back. */
	type Notice =
		| { kind: 'trashed'; id: number; path: string }
		| { kind: 'restored'; path: string }
		| { kind: 'failed'; path: string; error: string }
		| { kind: 'kept' }
		| { kind: 'keptChosen' }
		| { kind: 'shown' };

	let view = $state<View>('open');
	let found = $state<DuplicatesPage | null>(null);
	let problem = $state<string | null>(null);
	/** The folders that stay, per group. Starts with the suggestion, if there is one. */
	let chosen = $state<Record<string, number[]>>({});
	let busy = $state(false);
	let notices = $state<Notice[]>([]);
	let noticeList = $state<HTMLElement | null>(null);
	let actionProblem = $state<string | null>(null);

	// Folders put away as duplicates; the other folders of the trash are on "Ordner ohne Buch".
	let trash = $state<TrashedItem[]>([]);

	let dialog = $state<HTMLDialogElement | null>(null);
	let asked = $state<{ staying: DuplicateMember[]; going: DuplicateMember[] } | null>(null);

	async function load(): Promise<void> {
		try {
			const loaded = await listDuplicates(view === 'kept');
			for (const group of loaded.groups) {
				if (group.key in chosen) continue;
				chosen[group.key] = group.suggested_item_id === null ? [] : [group.suggested_item_id];
			}
			found = loaded;
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	async function loadTrash(): Promise<void> {
		try {
			trash = (await listTrash()).filter((entry) => entry.reason === 'duplicate');
		} catch {
			// The list of groups says what is wrong; the trash is only an extra.
		}
	}

	// Say what happened where the person can see it: the list may be scrolled far down.
	$effect(() => {
		if (notices.length > 0) noticeList?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
	});

	function pickView(next: View): void {
		if (view === next) return;
		view = next;
		found = null;
		notices = [];
		actionProblem = null;
		void load();
	}

	function ask(group: DuplicateGroup): void {
		const stays = (member: DuplicateMember) => chosen[group.key].includes(member.library_item_id);
		asked = {
			staying: group.members.filter(stays),
			going: group.members.filter((member) => !stays(member))
		};
		actionProblem = null;
		dialog?.showModal();
	}

	function closeDialog(): void {
		dialog?.close();
	}

	async function confirm(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		if (!asked) return;
		busy = true;
		actionProblem = null;
		try {
			const result = await resolveDuplicates(
				asked.staying.map((member) => member.library_item_id),
				asked.going.map((member) => member.library_item_id)
			);
			notices = [
				...result.trashed.map((entry): Notice => ({
					kind: 'trashed',
					id: entry.library_item_id,
					path: entry.path
				})),
				...result.failed.map((entry): Notice => ({
					kind: 'failed',
					path: entry.path,
					error: entry.error
				})),
				...(result.kept.length > 1 ? [{ kind: 'keptChosen' } as const] : [])
			];
			closeDialog();
			await Promise.all([load(), loadTrash()]);
		} catch (cause) {
			actionProblem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	async function restore(id: number, path: string): Promise<void> {
		busy = true;
		actionProblem = null;
		try {
			await restoreItem(id);
			notices = [{ kind: 'restored', path }];
			await Promise.all([load(), loadTrash()]);
		} catch (cause) {
			actionProblem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	async function keepAll(group: DuplicateGroup, kept: boolean): Promise<void> {
		busy = true;
		actionProblem = null;
		try {
			await keepDuplicates(
				group.members.map((member) => member.library_item_id),
				kept
			);
			notices = [{ kind: kept ? 'kept' : 'shown' }];
			await load();
		} catch (cause) {
			actionProblem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	function duration(seconds: number): string {
		return durationParts(seconds)
			.map((part) => t(part.key, { count: part.count }))
			.join(' ');
	}

	/** What tells this folder from the others, the most telling first. */
	function facts(member: DuplicateMember): string[] {
		const list: string[] = [];
		if (member.audio_format) list.push(member.audio_format.toUpperCase());
		if (member.bitrate_kbps) list.push(t('duplicates.fact.bitrate', { kbps: member.bitrate_kbps }));
		if (member.size_bytes !== null) list.push(formatBytes(member.size_bytes, i18n.locale));
		if (member.duration_seconds) list.push(duration(member.duration_seconds));
		list.push(t('duplicates.fact.files', { count: member.file_count }));
		if (member.abridged !== null) {
			list.push(t(member.abridged ? 'edition.abridged' : 'edition.unabridged'));
		}
		if (member.kind === 'audio_drama') list.push(t('edition.kind.audioDrama'));
		return list;
	}

	function details(member: DuplicateMember): string[] {
		const list: string[] = [];
		if (member.narrators.length > 0) {
			list.push(t('duplicates.fact.narrators', { names: member.narrators.join(', ') }));
		}
		if (member.series && member.position) {
			list.push(t('duplicates.fact.volume', { series: member.series, position: member.position }));
		} else if (member.series) {
			list.push(member.series);
		}
		if (member.book_id === null) list.push(t('duplicates.fact.unlinked'));
		if (member.managed) list.push(t('duplicates.fact.managed'));
		list.push(t('duplicates.fact.added', { when: formatDate(member.added_at, i18n.locale) }));
		return list;
	}

	const anyListened = $derived(asked?.going.some((member) => (member.listeners ?? 0) > 0));

	onMount(() => {
		void load();
		void loadTrash();
	});
</script>

<p class="mb-2">
	<a
		href={resolve('/library')}
		class="inline-flex items-center gap-1 text-sm text-fg-muted hover:text-fg"
	>
		<ArrowLeft class="size-4" aria-hidden="true" />
		{t('library.title')}
	</a>
</p>

<PageHeader
	title={t('duplicates.title')}
	note={found
		? found.open > 0
			? t('duplicates.note.open', { count: found.open })
			: t('duplicates.note.none')
		: undefined}
/>

<div class="flex max-w-4xl flex-col gap-4 uw:max-w-none">
	<p class="text-fg-muted">{t('duplicates.help')}</p>

	<div
		class="flex gap-x-6 border-b border-border"
		role="group"
		aria-label={t('duplicates.view.label')}
	>
		{#each ['open', 'kept'] as const as name (name)}
			<button
				type="button"
				onclick={() => pickView(name)}
				aria-pressed={view === name}
				class={[
					'-mb-px inline-flex h-10.5 shrink-0 items-center gap-1.5 border-b-2 text-sm font-semibold whitespace-nowrap',
					view === name ? 'border-fg text-fg' : 'border-transparent text-fg-muted hover:text-fg'
				]}
			>
				{t(`duplicates.view.${name}`)}
				{#if found}
					<span class="text-[0.78125rem] font-medium text-fg-faint tabular-nums">
						{name === 'open' ? found.open : found.kept}
					</span>
				{/if}
			</button>
		{/each}
	</div>

	{#if notices.length > 0}
		<ul bind:this={noticeList} class="grid scroll-mt-24 gap-2" role="status">
			{#each notices as notice, index (index)}
				<li
					class="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border border-border bg-surface-raised px-4 py-2.5 text-sm"
				>
					{#if notice.kind === 'trashed'}
						<span class="size-1.5 shrink-0 rounded-full bg-ok" aria-hidden="true"></span>
						<span class="min-w-0 flex-1 basis-64 wrap-anywhere">
							{t('duplicates.done', { path: notice.path })}
						</span>
						<button
							type="button"
							onclick={() => restore(notice.id, notice.path)}
							disabled={busy}
							class="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-1 font-medium hover:bg-surface-sunken disabled:opacity-50"
						>
							<Undo2 class="size-4" aria-hidden="true" />
							{t('duplicates.undo')}
						</button>
					{:else if notice.kind === 'failed'}
						<span class="size-1.5 shrink-0 rounded-full bg-danger" aria-hidden="true"></span>
						<span class="min-w-0 flex-1 wrap-anywhere">
							{t('duplicates.failed', { path: notice.path, error: notice.error })}
						</span>
					{:else}
						<span class="size-1.5 shrink-0 rounded-full bg-ok" aria-hidden="true"></span>
						<span class="min-w-0 flex-1 wrap-anywhere">
							{#if notice.kind === 'restored'}
								{t('duplicates.undone', { path: notice.path })}
							{:else if notice.kind === 'kept'}
								{t('duplicates.keptAll')}
							{:else if notice.kind === 'keptChosen'}
								{t('duplicates.keptChosen')}
							{:else}
								{t('duplicates.shownAgain')}
							{/if}
						</span>
					{/if}
				</li>
			{/each}
		</ul>
	{/if}
	{#if actionProblem && !asked}
		<p class="text-sm text-danger" role="alert">{actionProblem}</p>
	{/if}

	{#if problem}
		<p class="text-danger" role="alert">{problem}</p>
	{:else if found === null}
		<p class="text-fg-muted">{t('common.loading')}</p>
	{:else if found.groups.length === 0}
		<div
			class="grid justify-items-center gap-2 rounded-lg border border-dashed border-border bg-surface-raised px-6 py-14 text-center text-fg-muted"
		>
			<CopyCheck class="size-10" aria-hidden="true" />
			<p class="max-w-md text-fg">
				{view === 'kept' ? t('duplicates.emptyKept') : t('duplicates.empty')}
			</p>
			{#if view === 'open'}
				<p class="max-w-md text-sm">{t('duplicates.emptyHelp')}</p>
			{/if}
		</div>
	{:else}
		{#if found.listening !== 'ok'}
			<p class="text-sm text-fg-muted">{t(`duplicates.listening.${found.listening}`)}</p>
		{/if}
		{#each found.groups as group (group.key)}
			{@const staying = chosen[group.key] ?? []}
			{@const allStay = staying.length === group.members.length}
			{@const blocked = group.members.some(
				(member) => !staying.includes(member.library_item_id) && member.blocked
			)}
			<section
				class="rounded-lg border border-border bg-surface-raised"
				aria-labelledby="group-{group.key}"
			>
				<header class="grid gap-1.5 border-b border-border px-4 py-3">
					<div class="flex flex-wrap items-center gap-x-3 gap-y-1.5">
						<h2 id="group-{group.key}" class="min-w-0 text-base font-semibold">
							{group.title}
						</h2>
						{#each group.reasons as reason (reason)}
							<StatusBadge
								label={t(`duplicates.reason.${reason}`)}
								tone={reason === 'same_book' ? 'ok' : reason === 'other_language' ? 'busy' : 'warn'}
							/>
						{/each}
					</div>
					{#if group.authors.length > 0}
						<p class="text-sm text-fg-muted">{group.authors.join(', ')}</p>
					{/if}
					<p class="text-sm text-fg-muted">
						{t(`duplicates.reasonHelp.${group.reasons[group.reasons.length - 1]}`)}
					</p>
				</header>

				<fieldset disabled={group.kept}>
					<legend class="sr-only">{t('duplicates.choose')}</legend>
					<ul class="divide-y divide-border">
						{#each group.members as member (member.library_item_id)}
							{@const isChosen = !group.kept && staying.includes(member.library_item_id)}
							<li>
								<label
									class={[
										'grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 px-4 py-3',
										group.kept ? '' : 'cursor-pointer',
										isChosen ? 'bg-accent-soft' : group.kept ? '' : 'hover:bg-surface-sunken'
									]}
								>
									{#if group.kept}
										<span class="w-0"></span>
									{:else}
										<input
											type="checkbox"
											value={member.library_item_id}
											bind:group={chosen[group.key]}
											aria-label={t('duplicates.keepThis', { path: member.path })}
											class="mt-1 size-4 accent-accent"
										/>
									{/if}
									<span class="grid min-w-0 gap-1">
										<span class="flex flex-wrap items-center gap-x-2 gap-y-1">
											<span class="font-mono text-sm wrap-anywhere">{member.path}</span>
											{#if group.suggested_item_id === member.library_item_id}
												<StatusBadge label={t('duplicates.suggested')} tone="ok" />
											{/if}
										</span>
										<span class="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
											<LanguageBadge language={member.language} />
											<span>{facts(member).join(' · ')}</span>
										</span>
										<span class="text-sm text-fg-muted">{details(member).join(' · ')}</span>
										{#if member.listeners !== null}
											<span
												class={[
													'flex items-start gap-1.5 text-sm',
													member.listeners > 0 ? 'text-fg' : 'text-fg-muted'
												]}
											>
												<Headphones class="mt-[0.1875rem] size-3.5 shrink-0" aria-hidden="true" />
												{member.listeners > 0
													? t('duplicates.listened', {
															count: member.listeners,
															time: duration(member.listened_seconds ?? 0)
														})
													: t('duplicates.notListened')}
											</span>
										{/if}
										{#if group.suggested_item_id === member.library_item_id && group.suggested_because}
											<span class="text-sm text-fg-muted">
												{t(`duplicates.suggested.${group.suggested_because}`)}
											</span>
										{/if}
										{#if member.blocked && !group.kept}
											<span class="text-sm text-warn">
												{t('duplicates.blocked', { reason: member.blocked })}
											</span>
										{/if}
									</span>
								</label>
							</li>
						{/each}
					</ul>
				</fieldset>

				<footer
					class="flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-border px-4 py-3"
				>
					{#if group.kept}
						<button
							type="button"
							onclick={() => keepAll(group, false)}
							disabled={busy}
							class="rounded-md border border-border px-3 py-1.5 text-sm font-medium hover:bg-surface-sunken disabled:opacity-50"
						>
							{t('duplicates.showAgain')}
						</button>
					{:else}
						{#if !allStay}
							<button
								type="button"
								onclick={() => ask(group)}
								disabled={busy || staying.length === 0 || blocked}
								class="inline-flex items-center gap-1.5 rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50"
							>
								<Trash2 class="size-4" aria-hidden="true" />
								{t('duplicates.resolve')}
							</button>
						{/if}
						<!-- With everything ticked there is no rest: keeping all is the one thing to do. -->
						<button
							type="button"
							onclick={() => keepAll(group, true)}
							disabled={busy}
							title={t('duplicates.keepAllHelp')}
							class={[
								'rounded-md border px-3 py-1.5 text-sm font-medium disabled:opacity-50',
								allStay
									? 'border-accent bg-accent text-accent-fg'
									: 'border-border hover:bg-surface-sunken'
							]}
						>
							{t('duplicates.keepAll')}
						</button>
					{/if}
				</footer>
			</section>
		{/each}
	{/if}

	{#if trash.length > 0}
		<details class="rounded-lg border border-border bg-surface-raised px-4 py-3">
			<summary class="flex cursor-pointer items-center gap-2 font-medium">
				<Trash2 class="size-4 text-fg-muted" aria-hidden="true" />
				{t('duplicates.trash.title', { count: trash.length })}
			</summary>
			<p class="mt-2 text-sm text-fg-muted">
				{t('duplicates.trash.help', { folder: TRASH_FOLDER })}
			</p>
			<ul class="mt-2 divide-y divide-border">
				{#each trash as entry (entry.id)}
					<li class="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
						<div class="grid min-w-0 flex-1 basis-64 gap-0.5">
							<span class="font-mono text-sm wrap-anywhere">{entry.path}</span>
							<span class="text-xs wrap-anywhere text-fg-muted">
								{#if entry.kept_path}{t('duplicates.trash.kept', { path: entry.kept_path })}{/if}
								{#if entry.trashed_at}
									· {t('unmatched.trash.when', {
										when: formatRelative(entry.trashed_at, i18n.locale),
										by: entry.trashed_by ?? '?'
									})}
								{/if}
							</span>
						</div>
						<button
							type="button"
							onclick={() => restore(entry.id, entry.path)}
							disabled={busy}
							class="rounded-md border border-border px-3 py-1 text-sm hover:bg-surface-sunken disabled:opacity-50"
						>
							{t('duplicates.trash.restore')}
						</button>
					</li>
				{/each}
			</ul>
		</details>
	{/if}
</div>

<dialog
	bind:this={dialog}
	onclose={() => (asked = null)}
	aria-labelledby="duplicates-dialog-title"
	class="m-auto w-[min(38rem,calc(100vw-2rem))] rounded-lg border border-border bg-surface-raised p-0 text-fg shadow-xl backdrop:bg-black/50"
>
	{#if asked}
		<form onsubmit={confirm} class="grid max-h-[85vh] grid-rows-[auto_1fr_auto]">
			<header class="flex items-start justify-between gap-3 border-b border-border px-4 py-3">
				<h2 id="duplicates-dialog-title" class="text-lg font-semibold">
					{t('duplicates.confirm.title')}
				</h2>
				<button
					type="button"
					onclick={closeDialog}
					class="rounded-md p-1 text-fg-muted hover:bg-surface-sunken hover:text-fg"
					aria-label={t('duplicates.confirm.cancel')}
				>
					<X class="size-5" aria-hidden="true" />
				</button>
			</header>

			<div class="grid content-start gap-4 overflow-y-auto px-4 py-3 text-sm">
				<div class="grid gap-1">
					<p class="font-medium">{t('duplicates.confirm.keep')}</p>
					<ul class="grid gap-1">
						{#each asked.staying as member (member.library_item_id)}
							<li class="font-mono wrap-anywhere">{member.path}</li>
						{/each}
					</ul>
				</div>
				<div class="grid gap-1">
					<p class="font-medium">{t('duplicates.confirm.trash')}</p>
					<ul class="grid gap-1">
						{#each asked.going as member (member.library_item_id)}
							<li class="font-mono wrap-anywhere">{member.path}</li>
						{/each}
					</ul>
				</div>
				<div class="grid gap-1 rounded-md bg-surface-sunken px-3 py-2 text-fg-muted">
					<p>{t('duplicates.confirm.note', { folder: TRASH_FOLDER })}</p>
					<p>{t('duplicates.confirm.abs')}</p>
				</div>
				{#if anyListened}
					<p class="text-warn">{t('duplicates.confirm.listened')}</p>
				{/if}
				{#if actionProblem}
					<p class="text-danger" role="alert">{actionProblem}</p>
				{/if}
			</div>

			<footer class="flex justify-end gap-2 border-t border-border px-4 py-3">
				<button
					type="button"
					onclick={closeDialog}
					class="rounded-md px-3 py-1.5 text-sm text-fg-muted hover:bg-surface-sunken hover:text-fg"
				>
					{t('duplicates.confirm.cancel')}
				</button>
				<button
					type="submit"
					disabled={busy}
					class="rounded-md bg-accent px-4 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50"
				>
					{t('duplicates.confirm.yes')}
				</button>
			</footer>
		</form>
	{/if}
</dialog>
