<script lang="ts">
	import type { RequestProgress } from '#lib/api/wishes.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import LibraryLink from '#lib/components/LibraryLink.svelte';
	import StatusBadge from './StatusBadge.svelte';
	import {
		barFraction,
		etaText,
		hintText,
		requestSteps,
		stageLabel,
		stageTone,
		volumeSummary
	} from './progress';

	/**
	 * Where a request stands (AP-190) and the way to the book in Audiobookshelf (AP-191).
	 * `compact`: one line with badge, bar and hint, for lists. Otherwise with the steps.
	 * `badge` false: the caller shows its own status badge (admins see the backend status).
	 */
	let {
		progress,
		compact = false,
		badge = true
	}: { progress: RequestProgress; compact?: boolean; badge?: boolean } = $props();

	const steps = $derived(compact ? [] : requestSteps(progress));
	const hint = $derived(hintText(progress, t, i18n.locale));
	const fraction = $derived(barFraction(progress));
	const details = $derived(
		[
			progress.percent !== null ? t('request.percent', { percent: progress.percent }) : null,
			progress.eta_seconds !== null ? etaText(progress.eta_seconds, t) : null
		].filter((part): part is string => part !== null)
	);
	const toneBar = {
		busy: 'bg-info',
		ok: 'bg-ok',
		warn: 'bg-warn',
		danger: 'bg-danger',
		muted: 'bg-fg-muted'
	} as const;
	const tone = $derived(stageTone(progress));
</script>

<div class="grid gap-1.5">
	{#if steps.length > 0}
		<ol class="flex flex-wrap items-center gap-x-1 gap-y-1 text-xs" aria-label={t('request.steps')}>
			{#each steps as step, index (step.stage)}
				{#if index > 0}<li class="text-fg-muted" aria-hidden="true">›</li>{/if}
				<li
					class={[
						'rounded-full px-2 py-0.5',
						step.state === 'current' && 'bg-accent-soft font-medium text-fg',
						step.state === 'done' && 'text-ok',
						step.state === 'todo' && 'text-fg-muted'
					]}
					aria-current={step.state === 'current' ? 'step' : undefined}
				>
					{t(stageLabel[step.stage])}
					<span class="sr-only">
						({step.state === 'done'
							? t('request.stepDone')
							: step.state === 'current'
								? t('request.stepCurrent')
								: ''})
					</span>
				</li>
			{/each}
		</ol>
	{/if}

	<div class="flex flex-wrap items-center gap-x-3 gap-y-1">
		{#if badge}
			<StatusBadge label={t(stageLabel[progress.stage])} {tone} />
		{/if}
		{#if fraction !== null}
			<div
				class="h-1.5 w-32 overflow-hidden rounded-full bg-surface-sunken"
				role="progressbar"
				aria-label={t(stageLabel[progress.stage])}
				aria-valuemin="0"
				aria-valuemax="100"
				aria-valuenow={Math.round(fraction * 100)}
			>
				<div class={['h-full', toneBar[tone]]} style:width={`${Math.round(fraction * 100)}%`}></div>
			</div>
		{/if}
		{#if details.length > 0}
			<span class="text-sm text-fg-muted">{details.join(' · ')}</span>
		{/if}
		{#if progress.library_url}<LibraryLink href={progress.library_url} />{/if}
	</div>

	{#if progress.volumes}
		<p class="text-sm">{volumeSummary(progress.volumes, t)}</p>
	{/if}
	{#if hint}
		<p class="text-sm">{hint}</p>
	{/if}
</div>
