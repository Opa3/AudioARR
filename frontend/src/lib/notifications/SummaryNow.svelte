<script lang="ts">
	import { sendAdminSummary } from '#lib/api/notifications.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { t } from '#lib/i18n/index.svelte.ts';

	/** Sends the weekly summary of the admins right away, to try it out. */

	let { onsent }: { onsent?: () => void } = $props();

	let busy = $state(false);
	let problem = $state<string | null>(null);
	let notice = $state<string | null>(null);

	async function send(): Promise<void> {
		busy = true;
		problem = null;
		notice = null;
		try {
			const result = await sendAdminSummary();
			if (result.skipped === 'no_channel') problem = t('summary.noChannel');
			else if (result.sent > 0) notice = t('summary.sent');
			if (result.failed.length > 0) problem = result.failed.join(' · ');
			onsent?.();
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}
</script>

<section
	class="rounded-lg border border-border bg-surface-raised"
	aria-labelledby="summary-now-title"
>
	<div class="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
		<div class="min-w-0 flex-1 basis-64">
			<h2 id="summary-now-title" class="font-semibold">{t('summary.admin.try')}</h2>
			<p class="mt-0.5 text-sm text-fg-muted">{t('summary.admin.tryHelp')}</p>
		</div>
		<button
			type="button"
			onclick={send}
			disabled={busy}
			class="rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken disabled:opacity-50"
		>
			{t('summary.admin.sendNow')}
		</button>
	</div>
	{#if problem}
		<p class="border-t border-border px-4 py-2 text-sm text-danger" role="alert">{problem}</p>
	{:else if notice}
		<p class="border-t border-border px-4 py-2 text-sm text-ok" role="status">{notice}</p>
	{/if}
</section>
