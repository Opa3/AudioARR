<script lang="ts">
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { can } from '#lib/api/auth.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import {
		createReport,
		listReports,
		reportReasons,
		type Report,
		type ReportReason
	} from '#lib/api/reports.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { CircleAlert } from '@lucide/svelte';
	import { reasonLabel } from './labels';

	/**
	 * "Report a problem" for a book in the library (AP-174): reason and free text, then on to the
	 * report. Open reports about the book are linked instead of asking twice. Reporting needs
	 * `report_issues` (AP-180); without it only the open reports show. `admin`: links into the
	 * admin area. `portal`: the buttons of the request app (44px, its corners) for everyone there.
	 */
	let {
		bookId,
		wishId = null,
		admin,
		portal = false
	}: { bookId: number; wishId?: number | null; admin: boolean; portal?: boolean } = $props();

	const fieldId = $props.id();
	const mayReport = $derived(can(page.data.auth?.user, 'report_issues'));
	let open = $state(false);
	let reason = $state<ReportReason>('broken_file');
	let text = $state('');
	let busy = $state(false);
	let problem = $state<string | null>(null);
	let existing = $state<Report[]>([]);

	$effect(() => {
		const book = bookId;
		listReports({ bookId: book, status: 'open', limit: 5 }).then(
			(found) => (existing = found),
			() => (existing = [])
		);
	});

	async function send(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		busy = true;
		problem = null;
		try {
			const report = await createReport({ book_id: bookId, wish_id: wishId, reason, text });
			const id = String(report.id);
			await goto(admin ? resolve('/reports/[id]', { id }) : resolve('/app/reports/[id]', { id }));
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	/** The secondary button of the request app, as "Für später merken". */
	const secondary =
		'inline-flex h-button-sm items-center gap-2 rounded-button border border-fg/30 px-4 text-[0.9375rem] font-semibold text-fg hover:border-fg/60 disabled:opacity-50';
</script>

<div class="grid gap-2 text-sm">
	{#if existing.length > 0}
		<p class="flex flex-wrap items-center gap-x-2 gap-y-1">
			<span class="text-fg-muted">{t('report.form.already')}</span>
			{#each existing as report (report.id)}
				<a
					href={admin
						? resolve('/reports/[id]', { id: String(report.id) })
						: resolve('/app/reports/[id]', { id: String(report.id) })}
					class="link">{t(reasonLabel[report.reason])}</a
				>
			{/each}
		</p>
	{/if}
	{#if !mayReport}
		<!-- Without report_issues there is no button. -->
	{:else if !open}
		<div>
			<button
				type="button"
				onclick={() => (open = true)}
				class={portal
					? secondary
					: 'inline-flex items-center gap-1.5 rounded-md border border-border px-2.5 py-1 text-fg-muted hover:bg-surface-sunken hover:text-fg'}
			>
				<CircleAlert class="size-4" aria-hidden="true" />
				{t('report.button')}
			</button>
		</div>
	{:else}
		<form
			onsubmit={send}
			class="grid max-w-lg gap-3 rounded-lg border border-border bg-surface px-4 py-3"
			aria-labelledby={`${fieldId}-title`}
		>
			<h3 id={`${fieldId}-title`} class="font-semibold">{t('report.form.title')}</h3>
			<div class="grid gap-1">
				<label for={`${fieldId}-reason`} class="text-fg-muted">{t('report.form.reason')}</label>
				<select
					id={`${fieldId}-reason`}
					bind:value={reason}
					class="rounded-md border border-border bg-surface px-3 py-1.5"
				>
					{#each reportReasons as option (option)}
						<option value={option}>{t(reasonLabel[option])}</option>
					{/each}
				</select>
			</div>
			<div class="grid gap-1">
				<label for={`${fieldId}-text`} class="text-fg-muted">{t('report.form.text')}</label>
				<textarea
					id={`${fieldId}-text`}
					bind:value={text}
					rows="3"
					maxlength="4000"
					placeholder={t('report.form.placeholder')}
					class="rounded-md border border-border bg-surface px-3 py-1.5"></textarea>
			</div>
			<!-- The request app says what went wrong in its words, not in red. -->
			{#if problem}
				<p class={portal ? 'text-fg' : 'text-danger'} role="alert">{problem}</p>
			{/if}
			<div class="flex flex-wrap gap-2">
				<button
					type="submit"
					disabled={busy}
					class={portal
						? 'inline-flex h-button-sm items-center rounded-button bg-accent px-5 text-[0.9375rem] font-bold text-accent-fg hover:bg-accent/90 disabled:opacity-50'
						: 'rounded-md bg-accent px-3 py-1.5 font-medium text-accent-fg disabled:opacity-50'}
				>
					{t('report.form.send')}
				</button>
				<button
					type="button"
					onclick={() => (open = false)}
					class={portal
						? secondary
						: 'rounded-md border border-border px-3 py-1.5 hover:bg-surface-sunken'}
				>
					{t('report.form.cancel')}
				</button>
			</div>
		</form>
	{/if}
</div>
