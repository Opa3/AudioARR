<script lang="ts">
	import { importByHand, type ImportJob } from '#lib/api/imports.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { t } from '#lib/i18n/index.svelte.ts';

	let {
		wishId,
		initialPath = '',
		open = false,
		bare = false,
		onimport
	}: {
		wishId: number;
		/** Suggested path, e.g. the source of an earlier import. */
		initialPath?: string;
		/** Opens the form, e.g. when a decision is needed. Closing stays up to the person. */
		open?: boolean;
		/** Only the form, without the folding box: for a place that already has its own heading. */
		bare?: boolean;
		onimport: (job: ImportJob) => void;
	} = $props();

	// Taken over once; the person edits it from there.
	// svelte-ignore state_referenced_locally
	let path = $state(initialPath);
	let busy = $state(false);
	let problem = $state<string | null>(null);
	let expanded = $state(false);

	$effect(() => {
		if (open) expanded = true;
	});

	async function submit(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		busy = true;
		problem = null;
		try {
			onimport(await importByHand(path.trim(), wishId));
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}
</script>

{#snippet form()}
	<form onsubmit={submit} class="grid gap-2">
		<label for="manual-import-path" class="text-sm">{t('import.manual.path')}</label>
		<input
			id="manual-import-path"
			bind:value={path}
			required
			minlength="2"
			spellcheck="false"
			autocomplete="off"
			placeholder="/downloads/audioarr/…"
			class="rounded-md border border-border bg-surface px-3 py-1.5 font-mono text-sm"
		/>
		<p class="text-xs text-fg-muted">{t('import.manual.hint')}</p>
		<div class="flex flex-wrap items-center gap-2">
			<button
				type="submit"
				disabled={busy || path.trim().length < 2}
				class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50"
			>
				{t('import.manual.submit')}
			</button>
			{#if problem}
				<p class="text-sm text-danger" role="alert">{problem}</p>
			{/if}
		</div>
	</form>
{/snippet}

{#if bare}
	{@render form()}
{:else}
	<details bind:open={expanded} class="rounded-lg border border-border bg-surface-raised px-4 py-3">
		<summary class="cursor-pointer font-medium">{t('import.manual.title')}</summary>
		<div class="mt-3">{@render form()}</div>
	</details>
{/if}
