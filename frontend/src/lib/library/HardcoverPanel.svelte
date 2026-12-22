<script lang="ts">
	import { compareWithHardcover, type HardcoverCheck } from '#lib/api/hardcover.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { getSection } from '#lib/api/settings.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { onMount } from 'svelte';

	let {
		seriesId,
		onchange
	}: {
		seriesId: number;
		/** Volume numbers were filled in: reload the series. */
		onchange: () => void;
	} = $props();

	let enabled = $state(false);
	let busy = $state(false);
	let problem = $state<string | null>(null);
	let check = $state<HardcoverCheck | null>(null);

	onMount(async () => {
		try {
			enabled = (await getSection('hardcover')).enabled;
		} catch {
			enabled = false;
		}
	});

	async function compare(): Promise<void> {
		busy = true;
		problem = null;
		try {
			check = await compareWithHardcover(seriesId);
			if (check.filled.length > 0) onchange();
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}
</script>

{#if enabled}
	<section
		class="grid gap-2 rounded-lg border border-border bg-surface-raised px-4 py-3"
		aria-labelledby="hardcover-title"
	>
		<div class="flex flex-wrap items-center justify-between gap-2">
			<div class="grid gap-0.5">
				<h2 id="hardcover-title" class="font-semibold">{t('hardcover.title')}</h2>
				<p class="text-sm text-fg-muted">{t('hardcover.help')}</p>
			</div>
			<button
				type="button"
				onclick={compare}
				disabled={busy}
				class="rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken disabled:opacity-50"
			>
				{busy ? t('hardcover.comparing') : t('hardcover.compare')}
			</button>
		</div>
		{#if problem}<p class="text-sm text-danger" role="alert">{problem}</p>{/if}
		{#if check}
			<div class="grid gap-2 text-sm" role="status">
				{#if check.hardcover_id === null}
					<p class="text-fg-muted">{t('hardcover.notFound')}</p>
				{:else}
					<p>
						{t('hardcover.found', { name: check.hardcover_name ?? '' })}
						{#if check.filled.length === 0 && check.different.length === 0 && check.missing.length === 0}
							{t('hardcover.allFine')}
						{/if}
					</p>
					{#if check.filled.length > 0}
						<div>
							<p class="font-medium">{t('hardcover.filled')}</p>
							<ul class="list-inside list-disc text-fg-muted">
								{#each check.filled as item (item.book_id)}
									<li>{t('hardcover.volume', { position: item.position, title: item.title })}</li>
								{/each}
							</ul>
						</div>
					{/if}
					{#if check.different.length > 0}
						<div>
							<p class="font-medium">{t('hardcover.different')}</p>
							<ul class="list-inside list-disc text-fg-muted">
								{#each check.different as item (item.book_id)}
									<li>
										{t('hardcover.differs', {
											title: item.title,
											ours: item.ours,
											theirs: item.theirs
										})}
									</li>
								{/each}
							</ul>
						</div>
					{/if}
					{#if check.missing.length > 0}
						<div>
							<p class="font-medium">{t('hardcover.missing')}</p>
							<ul class="list-inside list-disc text-fg-muted">
								{#each check.missing as item (item.position)}
									<li>
										{t('hardcover.volume', { position: item.position, title: item.title })}
										{#if item.release_year}({item.release_year}){/if}
									</li>
								{/each}
							</ul>
						</div>
					{/if}
				{/if}
			</div>
		{/if}
	</section>
{/if}
