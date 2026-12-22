<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import { portalSteps, type Standing } from './state.ts';

	/**
	 * The four steps of a request in words: Du fragst an, Ein Admin gibt frei, AudioARR besorgt
	 * es, Du hörst es. What is done is quiet, where it is now stands out. Nothing once a request
	 * ended. (The numbered journey of the book page follows in a later step.)
	 */
	let { standing }: { standing: Standing | null } = $props();

	const steps = $derived(portalSteps(standing));
</script>

{#if steps.length > 0}
	<ol class="flex flex-wrap items-center gap-x-1.5 gap-y-1 text-sm" aria-label={t('portal.steps')}>
		{#each steps as step, index (step.key)}
			{#if index > 0}<li class="text-fg-faint" aria-hidden="true">›</li>{/if}
			<li
				class={[
					step.state === 'now' && 'font-semibold text-fg',
					step.state === 'done' && 'text-fg-muted',
					step.state === 'todo' && 'text-fg-faint'
				]}
				aria-current={step.state === 'now' ? 'step' : undefined}
			>
				{t(step.key)}
				{#if step.state !== 'todo'}
					<span class="sr-only">
						({t(step.state === 'done' ? 'portal.step.done' : 'portal.step.now')})
					</span>
				{/if}
			</li>
		{/each}
	</ol>
{/if}
