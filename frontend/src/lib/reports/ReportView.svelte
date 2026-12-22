<script lang="ts">
	import { resolve } from '$app/paths';
	import { problemOf } from '#lib/api/problems.ts';
	import {
		answerReport,
		getReport,
		reopenReport,
		resolveReport,
		searchReportAgain,
		type Report,
		type ReportMessage
	} from '#lib/api/reports.ts';
	import LibraryLink from '#lib/components/LibraryLink.svelte';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { reloadOnLive } from '#lib/live.ts';
	import Cover from '#lib/wishes/Cover.svelte';
	import StatusBadge from '#lib/wishes/StatusBadge.svelte';
	import { reasonLabel, reportEvents, speakerOf, statusLabel, statusTone } from './labels';

	/**
	 * One report with its conversation (AP-174). Admins answer, resolve and search again; the
	 * reporter answers and resolves. The API answers 404 for reports of other people. In the
	 * request app (`area` "app") people who are not admins never see an admin's name.
	 */
	let {
		id,
		admin,
		login,
		area = 'admin'
	}: { id: number; admin: boolean; login: string | null; area?: 'admin' | 'app' } = $props();

	const fieldId = $props.id();
	let report = $state<Report | null>(null);
	let loadProblem = $state<string | null>(null);
	let reply = $state('');
	let busy = $state(false);
	let actionProblem = $state<string | null>(null);
	let confirmSearch = $state(false);

	async function load(): Promise<void> {
		try {
			report = await getReport(id);
			loadProblem = null;
		} catch (cause) {
			loadProblem = problemOf(cause).message ?? t('error.network');
		}
	}

	$effect(() => {
		void id;
		report = null;
		void load();
	});

	// Admins get the details and can pick the events of this report; others only hear about
	// events that name them.
	$effect(() =>
		reloadOnLive(load, {
			kinds: reportEvents,
			filter: (event) => !event.data || event.data.report_id === id
		})
	);

	async function act(step: () => Promise<Report>): Promise<void> {
		busy = true;
		actionProblem = null;
		try {
			report = await step();
			confirmSearch = false;
		} catch (cause) {
			actionProblem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	async function send(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		const text = reply.trim();
		if (!text) return;
		await act(() => answerReport(id, text));
		if (!actionProblem) reply = '';
	}

	async function sendAndResolve(): Promise<void> {
		const text = reply.trim();
		await act(() => resolveReport(id, text));
		if (!actionProblem) reply = '';
	}

	const hideAdminNames = $derived(area === 'app' && !admin);

	function authorName(message: ReportMessage): string {
		const speaker = speakerOf(message, hideAdminNames);
		if (speaker.kind === 'audioarr') return t('report.system');
		if (speaker.kind === 'admin') return t('report.anAdmin');
		return speaker.name;
	}

	const book = $derived(report?.book ?? null);
	const authors = $derived(book?.authors.map((author) => author.name).join(', ') ?? '');
	const own = $derived(report !== null && login !== null && report.reported_by === login);
	const resolved = $derived(report?.status === 'resolved');
</script>

{#if loadProblem && !report}
	<PageHeader title={t('report.title')} />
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
{:else if !report}
	<PageHeader title={t('report.title')} />
	<p class="text-fg-muted">{t('common.loading')}</p>
{:else}
	<PageHeader title={report.title} />
	<div class="grid max-w-3xl gap-6">
		<section class="flex gap-4 rounded-lg border border-border bg-surface-raised px-4 py-4">
			<Cover url={book?.cover_url ?? null} size="lg" />
			<div class="grid min-w-0 flex-1 content-start gap-1.5">
				{#if authors}<p>{authors}</p>{:else if !book}<p class="text-fg-muted">
						{t('report.bookGone')}
					</p>{/if}
				<div class="flex flex-wrap items-center gap-2">
					<StatusBadge label={t(statusLabel[report.status])} tone={statusTone[report.status]} />
					<span class="text-sm font-medium">{t(reasonLabel[report.reason])}</span>
				</div>
				<p class="text-xs text-fg-muted">
					{t('report.reported', { when: formatRelative(report.created_at, i18n.locale) })}
					{t('report.reportedBy', { name: report.reported_by })}
					{#if report.resolved_at && report.resolved_by}
						· {hideAdminNames
							? t('report.resolvedAt', { when: formatRelative(report.resolved_at, i18n.locale) })
							: t('report.resolvedInfo', {
									when: formatRelative(report.resolved_at, i18n.locale),
									name: report.resolved_by
								})}
					{/if}
				</p>
				<div class="flex flex-wrap items-center gap-x-3 gap-y-1 pt-1 text-sm">
					{#if report.library_url}<LibraryLink href={report.library_url} />{/if}
					{#if report.wish_id !== null && (admin || own)}
						<a
							href={admin
								? resolve('/wishes/[id]', { id: String(report.wish_id) })
								: resolve('/app/requests/[id]', { id: String(report.wish_id) })}
							class="link"
						>
							{t('report.request')}
						</a>
					{/if}
				</div>
				{#if report.replacement_wish_id !== null}
					<p class="text-sm">
						{t('report.replacement')}
						{#if admin}
							<a
								href={resolve('/wishes/[id]', { id: String(report.replacement_wish_id) })}
								class="link"
							>
								{t('report.replacementLink')}
							</a>
						{/if}
					</p>
				{/if}
				{#if admin && !resolved && report.book_id !== null}
					<div class="grid gap-2 pt-2">
						{#if !confirmSearch}
							<div>
								<button
									type="button"
									disabled={busy}
									onclick={() => (confirmSearch = true)}
									class="rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken disabled:opacity-50"
								>
									{t('report.searchAgain')}
								</button>
							</div>
						{:else}
							<div class="grid gap-2 rounded-md border border-warn px-3 py-2 text-sm">
								<p>{t('report.searchAgainHelp')}</p>
								<div class="flex flex-wrap gap-2">
									<button
										type="button"
										disabled={busy}
										onclick={() => act(() => searchReportAgain(id))}
										class="rounded-md bg-accent px-3 py-1.5 font-medium text-accent-fg disabled:opacity-50"
									>
										{t('report.searchAgainConfirm')}
									</button>
									<button
										type="button"
										onclick={() => (confirmSearch = false)}
										class="rounded-md border border-border px-3 py-1.5 hover:bg-surface-sunken"
									>
										{t('report.searchAgainCancel')}
									</button>
								</div>
							</div>
						{/if}
					</div>
				{/if}
			</div>
		</section>

		<section class="grid gap-3" aria-labelledby={`${fieldId}-conversation`}>
			<h2 id={`${fieldId}-conversation`} class="text-lg font-semibold">
				{t('report.conversation')}
			</h2>
			<ol class="grid gap-3">
				{#if report.text}
					<li class="grid gap-1 rounded-lg border border-border bg-surface-raised px-4 py-3">
						<p class="text-xs text-fg-muted">
							<span class="font-medium text-fg">{report.reported_by}</span>
							· {formatRelative(report.created_at, i18n.locale)}
						</p>
						<p class="whitespace-pre-line">{report.text}</p>
					</li>
				{/if}
				{#each report.messages ?? [] as message (message.id)}
					<li
						class={[
							'grid gap-1 rounded-lg border px-4 py-3',
							message.from_admin
								? 'border-accent/40 bg-accent-soft'
								: 'border-border bg-surface-raised'
						]}
					>
						<p class="flex flex-wrap items-center gap-x-1.5 text-xs text-fg-muted">
							<span class="font-medium text-fg">{authorName(message)}</span>
							{#if message.from_admin && message.author !== 'system' && !hideAdminNames}
								<span class="rounded-full border border-border px-1.5 text-[0.7rem]">
									{t('report.adminBadge')}
								</span>
							{/if}
							· {formatRelative(message.created_at, i18n.locale)}
						</p>
						<p class="whitespace-pre-line">{message.text}</p>
					</li>
				{/each}
			</ol>
			{#if !report.text && (report.messages ?? []).length === 0}
				<p class="text-fg-muted">{t('report.noMessages')}</p>
			{/if}

			<form onsubmit={send} class="grid gap-2">
				<label for={`${fieldId}-reply`} class="sr-only">{t('report.reply.label')}</label>
				<textarea
					id={`${fieldId}-reply`}
					bind:value={reply}
					rows="3"
					maxlength="4000"
					placeholder={t('report.reply.placeholder')}
					class="rounded-md border border-border bg-surface px-3 py-2"></textarea>
				{#if actionProblem}<p class="text-sm text-danger" role="alert">{actionProblem}</p>{/if}
				<div class="flex flex-wrap gap-2 text-sm">
					<button
						type="submit"
						disabled={busy || !reply.trim()}
						class="rounded-md bg-accent px-3 py-1.5 font-medium text-accent-fg disabled:opacity-50"
					>
						{t('report.reply.send')}
					</button>
					{#if !resolved}
						<button
							type="button"
							disabled={busy}
							onclick={sendAndResolve}
							class="rounded-md border border-border px-3 py-1.5 hover:bg-surface-sunken disabled:opacity-50"
						>
							{reply.trim() ? t('report.resolveWithReply') : t('report.resolve')}
						</button>
					{:else}
						<button
							type="button"
							disabled={busy}
							onclick={() => act(() => reopenReport(id))}
							class="rounded-md border border-border px-3 py-1.5 hover:bg-surface-sunken disabled:opacity-50"
						>
							{t('report.reopen')}
						</button>
					{/if}
				</div>
			</form>
		</section>
	</div>
{/if}
