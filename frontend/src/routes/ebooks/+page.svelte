<script lang="ts">
	import { page } from '$app/state';
	import { isAdmin } from '#lib/api/auth.ts';
	import {
		allEbooks,
		approveEbook,
		cancelEbook,
		ebookReleases,
		grabEbook,
		rejectEbook,
		retryEbook,
		type Ebook,
		type EbookAction,
		type EbookRelease,
		type EbookStatus
	} from '#lib/api/ebooks.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import EmptyState from '#lib/components/EmptyState.svelte';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import EbookCover from '#lib/ebooks/EbookCover.svelte';
	import { formatBytes, formatPercent } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { reloadOnLive } from '#lib/live.ts';
	import { BookOpen } from '@lucide/svelte';

	/** The e-book requests of everyone (docs/ebooks.md): decide, search again, pick a hit. */
	const admin = $derived(isAdmin(page.data.auth?.user));

	type Filter = 'waiting' | 'open' | 'done' | 'all';
	const filters: readonly Filter[] = ['waiting', 'open', 'done', 'all'];
	const inFilter: Record<Filter, readonly EbookStatus[] | null> = {
		waiting: ['awaiting_approval', 'not_found', 'failed'],
		open: ['searching', 'downloading'],
		done: ['done'],
		all: null
	};

	let filter = $state<Filter>('all');
	let ebooks = $state.raw<Ebook[] | null>(null);
	let problem = $state<string | null>(null);
	let busy = $state<number | null>(null);
	/** The request whose rejection is being written, and its reason. */
	let rejecting = $state<number | null>(null);
	let reason = $state('');
	/** The request whose hits are open. */
	let hitsOf = $state<number | null>(null);
	let hits = $state.raw<EbookRelease[] | null>(null);

	const shown = $derived.by(() => {
		const statuses = inFilter[filter];
		if (ebooks === null || statuses === null) return ebooks;
		return ebooks.filter((ebook) => statuses.includes(ebook.status));
	});

	async function load(): Promise<void> {
		try {
			ebooks = await allEbooks();
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	$effect(() => {
		void load();
		return reloadOnLive(() => void load(), { kinds: ['ebook.'] });
	});

	// The progress of a download changes without an event.
	const loading = $derived(ebooks?.some((ebook) => ebook.status === 'downloading') ?? false);
	$effect(() => {
		if (!loading) return;
		const timer = setInterval(() => void load(), 10_000);
		return () => clearInterval(timer);
	});

	function replace(changed: Ebook): void {
		ebooks = (ebooks ?? []).map((ebook) => (ebook.id === changed.id ? changed : ebook));
	}

	async function run(id: number, step: () => Promise<Ebook | null>): Promise<boolean> {
		if (busy !== null) return false;
		busy = id;
		problem = null;
		try {
			const changed = await step();
			if (changed) replace(changed);
			else await load();
			return true;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
			return false;
		} finally {
			busy = null;
		}
	}

	function act(ebook: Ebook, action: EbookAction): void {
		if (action === 'reject') {
			rejecting = ebook.id;
			reason = '';
			return;
		}
		const step: (id: number) => Promise<Ebook | null> = {
			approve: approveEbook,
			retry: retryEbook,
			cancel: (id: number) => cancelEbook(id)
		}[action];
		void run(ebook.id, () => step(ebook.id));
	}

	async function reject(event: SubmitEvent, id: number): Promise<void> {
		event.preventDefault();
		if (await run(id, () => rejectEbook(id, reason.trim()))) rejecting = null;
	}

	async function openHits(id: number): Promise<void> {
		if (hitsOf === id) {
			hitsOf = null;
			return;
		}
		hitsOf = id;
		hits = null;
		try {
			const found = await ebookReleases(id);
			if (hitsOf === id) hits = found;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
			hitsOf = null;
		}
	}

	async function grab(id: number, release: EbookRelease): Promise<void> {
		if (await run(id, () => grabEbook(id, release.id))) hitsOf = null;
	}

	const button =
		'rounded-md border border-border px-3 py-1.5 text-sm font-medium hover:bg-surface-sunken disabled:opacity-50';
	const tones: Partial<Record<EbookStatus, string>> = {
		awaiting_approval: 'text-warn',
		not_found: 'text-warn',
		failed: 'text-danger',
		done: 'text-ok'
	};
</script>

<svelte:head>
	<title>{t('ebooks.title')} · AudioARR</title>
</svelte:head>

<PageHeader title={t('ebooks.title')} />
<p class="mb-4 max-w-3xl text-fg-muted">{t('ebooks.intro')}</p>

<section class="grid gap-3">
	<div class="flex justify-end">
		<div
			class="flex rounded-md border border-border text-sm"
			role="group"
			aria-label={t('ebooks.filter.label')}
		>
			{#each filters as choice (choice)}
				<button
					type="button"
					onclick={() => (filter = choice)}
					aria-pressed={filter === choice}
					class={[
						'px-3 py-1',
						filter === choice ? 'bg-accent-soft text-fg' : 'text-fg-muted hover:text-fg'
					]}
				>
					{t(`ebooks.filter.${choice}`)}
				</button>
			{/each}
		</div>
	</div>

	{#if problem}
		<p class="text-danger" role="alert">{problem}</p>
	{/if}

	{#if shown === null}
		<p class="text-fg-muted">{problem ? '' : t('common.loading')}</p>
	{:else if shown.length === 0}
		<EmptyState icon={BookOpen} text={t('ebooks.empty')} />
	{:else}
		<ul class="divide-y divide-border rounded-lg border border-border bg-surface-raised">
			{#each shown as ebook (ebook.id)}
				<li class="grid gap-3 p-4">
					<div class="flex flex-wrap items-start gap-3">
						<EbookCover portrait={ebook.portrait_url} square={ebook.cover_url} />
						<div class="grid min-w-0 flex-1 basis-56 gap-0.5">
							<p class="font-semibold wrap-break-word">{ebook.title}</p>
							<p class="text-sm text-fg-muted">
								{ebook.authors.join(', ')} · {t(`settings.language.${ebook.language}`)}
								{#if ebook.requested_by}
									· {t('ebooks.by', {
										name: [ebook.requested_by, ...ebook.followers].join(', ')
									})}
								{/if}
							</p>
							<p class={['text-sm font-medium', tones[ebook.status]]}>
								{t(`ebooks.status.${ebook.status}`)}
								{#if ebook.progress !== null}
									· {formatPercent(ebook.progress, i18n.locale)}
								{/if}
								{#if ebook.file_format}
									· {ebook.file_format.toUpperCase()}
								{/if}
							</p>
							{#if ebook.status_message}
								<p class="text-sm wrap-break-word text-fg-muted">{ebook.status_message}</p>
							{/if}
							{#if ebook.library_url}
								<p class="text-sm">
									<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -- Audiobookshelf -->
									<a
										href={ebook.library_url}
										target="_blank"
										rel="external noopener noreferrer"
										class="link">{t('request.openInLibrary')}</a
									>
								</p>
							{/if}
						</div>
						<div class="flex flex-wrap gap-2">
							{#each ebook.actions as action (action)}
								<button
									type="button"
									disabled={busy !== null}
									onclick={() => act(ebook, action)}
									class={button}
								>
									{t(`ebooks.action.${action}`)}
								</button>
							{/each}
							{#if admin && ebook.status !== 'done' && ebook.status !== 'awaiting_approval'}
								<button
									type="button"
									onclick={() => openHits(ebook.id)}
									aria-expanded={hitsOf === ebook.id}
									class={button}
								>
									{t('ebooks.hits')}
								</button>
							{/if}
						</div>
					</div>

					{#if rejecting === ebook.id}
						<form onsubmit={(event) => reject(event, ebook.id)} class="flex flex-wrap gap-2">
							<input
								bind:value={reason}
								maxlength="500"
								placeholder={t('ebooks.reason')}
								aria-label={t('ebooks.reason')}
								class="min-w-0 flex-1 rounded-md border border-border bg-surface px-3 py-1.5 text-sm"
							/>
							<button type="submit" disabled={busy !== null} class={button}>
								{t('ebooks.action.reject')}
							</button>
							<button type="button" onclick={() => (rejecting = null)} class={button}>
								{t('common.back')}
							</button>
						</form>
					{/if}

					{#if hitsOf === ebook.id}
						{#if hits === null}
							<p class="text-sm text-fg-muted">{t('common.loading')}</p>
						{:else if hits.length === 0}
							<p class="text-sm text-fg-muted">{t('ebooks.noHits')}</p>
						{:else}
							<ul class="grid gap-2">
								{#each hits as release (release.id)}
									<li class="flex flex-wrap items-center gap-3 rounded-md border border-border p-3">
										<div class="grid min-w-0 flex-1 basis-56 gap-0.5 text-sm">
											<p class="font-medium wrap-anywhere">{release.title}</p>
											<p class="text-fg-muted">
												{release.indexer_name}
												{#if release.size_bytes !== null}
													· {formatBytes(release.size_bytes, i18n.locale)}
												{/if}
												{#if release.seeders !== null}
													· {t('ebooks.seeders', { count: release.seeders })}
												{/if}
												{#if release.freeleech}· Freeleech{/if}
											</p>
											{#each release.rejections as rejection, index (index)}
												<p class="text-warn">{rejection}</p>
											{/each}
										</div>
										<button
											type="button"
											disabled={busy !== null || !ebook.actions.includes('cancel')}
											onclick={() => grab(ebook.id, release)}
											class={button}
										>
											{t('ebooks.grab')}
										</button>
									</li>
								{/each}
							</ul>
						{/if}
					{/if}
				</li>
			{/each}
		</ul>
	{/if}
</section>
