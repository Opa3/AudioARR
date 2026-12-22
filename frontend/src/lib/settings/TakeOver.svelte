<script lang="ts">
	import {
		previewTransfer,
		takeOver,
		TRANSFER_GROUPS,
		type TransferGroup,
		type TransferPreview,
		type TransferResult
	} from '#lib/api/companion.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { bySection, count, sectionLabel, shown, stateText } from '#lib/settings/takeover.ts';
	import { CircleAlert, CircleCheck } from '@lucide/svelte';

	/** Called after download services were taken over, so the forms above show them. */
	let { ontaken }: { ontaken?: () => void } = $props();

	// What Filmarr has for the language model, the notification channels and the download
	// services, against what AudioARR has. Asked for once when the page opens.
	let previews = $state<Partial<Record<TransferGroup, TransferPreview>>>({});
	let failed = $state(false);
	let busy = $state<TransferGroup | null>(null);
	let results = $state<Partial<Record<TransferGroup, TransferResult>>>({});
	let overwrite = $state<Partial<Record<TransferGroup, boolean>>>({});

	async function load(): Promise<void> {
		failed = false;
		try {
			const answers = await Promise.all(TRANSFER_GROUPS.map((group) => previewTransfer(group)));
			previews = Object.fromEntries(TRANSFER_GROUPS.map((group, i) => [group, answers[i]]));
		} catch {
			failed = true;
		}
	}

	async function run(group: TransferGroup): Promise<void> {
		busy = group;
		try {
			const done = await takeOver(group, overwrite[group] === true);
			previews = { ...previews, [group]: done.preview };
			results = { ...results, [group]: done.result };
			if (group === 'downloads' && done.result.applied > 0) ontaken?.();
		} catch {
			failed = true;
		} finally {
			busy = null;
		}
	}

	$effect(() => {
		void load();
	});

	// One state for all three groups ("Filmarr is not set up") is said once, not three times.
	const first = $derived(previews[TRANSFER_GROUPS[0]]);
	const unavailable = $derived(first !== undefined && first.state !== 'ok' ? first : null);
</script>

<section class="rounded-lg border border-border bg-surface-raised" aria-labelledby="takeover-title">
	<header class="border-b border-border px-4 py-3">
		<h2 id="takeover-title" class="font-semibold">{t('takeover.title')}</h2>
		<p class="mt-0.5 text-sm text-fg-muted">{t('takeover.description')}</p>
	</header>

	{#if failed}
		<div class="grid justify-items-start gap-3 px-4 py-6" role="alert">
			<p class="text-danger">{t('takeover.failed')}</p>
			<button
				type="button"
				onclick={load}
				class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg"
			>
				{t('common.retry')}
			</button>
		</div>
	{:else if !first}
		<p class="px-4 py-6 text-fg-muted">{t('common.loading')}</p>
	{:else if unavailable}
		<div class="grid justify-items-start gap-3 px-4 py-4">
			<p class="flex items-start gap-2 text-sm">
				<CircleAlert class="mt-0.5 size-4 shrink-0 text-warn" aria-hidden="true" />
				<span>{stateText(unavailable.state)}</span>
			</p>
			<button
				type="button"
				onclick={load}
				class="rounded-md border border-border px-3 py-1.5 text-sm font-medium hover:bg-surface-sunken"
			>
				{t('takeover.again')}
			</button>
		</div>
	{:else}
		<div class="grid divide-y divide-border">
			{#each TRANSFER_GROUPS as group (group)}
				{@const preview = previews[group]}
				{@const result = results[group]}
				{#if preview}
					{@const fresh = count(preview.rows, 'new')}
					{@const different = count(preview.rows, 'different')}
					<div class="grid gap-3 px-4 py-4">
						<div>
							<h3 class="text-sm font-semibold">{t(`takeover.group.${group}`)}</h3>
							<p class="text-sm text-fg-muted">{t(`takeover.group.${group}.text`)}</p>
						</div>

						{#if preview.state !== 'ok'}
							<p class="text-sm text-fg-muted">{stateText(preview.state)}</p>
						{:else if preview.rows.length === 0}
							<p class="text-sm text-fg-muted">{t('takeover.nothing')}</p>
						{:else}
							{#each bySection(preview.rows) as entry (entry.section)}
								<div class="grid gap-1">
									<p class="text-sm font-medium">{sectionLabel(entry.section)}</p>
									<ul class="grid gap-0.5 text-sm">
										{#each entry.rows as row (row.field)}
											<li class="flex flex-wrap items-baseline gap-x-2">
												<code class="text-xs">{row.field}</code>
												<span
													class={[
														'rounded px-1.5 text-xs',
														row.status === 'new' && 'bg-accent/15 text-accent',
														row.status === 'different' && 'bg-warn/15 text-warn',
														row.status === 'same' && 'text-fg-muted'
													]}
												>
													{t(`takeover.status.${row.status}`)}
												</span>
												{#if !row.secret && row.status !== 'same' && shown(row.other)}
													<span class="text-fg-muted">
														Filmarr: {shown(row.other)}{#if row.status === 'different'}
															· {t('takeover.here')}: {shown(row.own)}{/if}
													</span>
												{/if}
											</li>
										{/each}
									</ul>
								</div>
							{/each}

							{#if different > 0}
								<label class="flex items-center gap-2 text-sm">
									<input
										type="checkbox"
										class="size-4 accent-accent"
										checked={overwrite[group] === true}
										onchange={(event) =>
											(overwrite = { ...overwrite, [group]: event.currentTarget.checked })}
									/>
									{t('takeover.overwrite', { count: different })}
								</label>
							{/if}

							<div class="flex flex-wrap items-center gap-2">
								<button
									type="button"
									onclick={() => run(group)}
									disabled={busy !== null || (fresh === 0 && !(overwrite[group] && different > 0))}
									class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50"
								>
									{busy === group ? t('takeover.working') : t('takeover.apply')}
								</button>
								<p class="text-sm text-fg-muted">
									{t('takeover.summary', { fresh, different })}
								</p>
							</div>
						{/if}

						{#if result}
							<div aria-live="polite" class="grid gap-1 text-sm">
								{#if result.applied > 0}
									<p class="flex items-center gap-2 text-ok">
										<CircleCheck class="size-4 shrink-0" aria-hidden="true" />
										{t('takeover.done', { count: result.applied })}
									</p>
								{/if}
								{#each Object.entries(result.errors) as [section, reason] (section)}
									<p class="flex items-start gap-2 text-danger">
										<CircleAlert class="mt-0.5 size-4 shrink-0" aria-hidden="true" />
										{t('takeover.error', { section: sectionLabel(section), reason })}
									</p>
								{/each}
							</div>
						{/if}
					</div>
				{/if}
			{/each}
		</div>
	{/if}
</section>
