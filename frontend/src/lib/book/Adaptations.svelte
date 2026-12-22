<script lang="ts">
	import { getAdaptations, type Adaptation } from '#lib/api/adaptations.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { ExternalLink, Play } from '@lucide/svelte';
	import { adaptationActions, adaptationName } from './adaptations.ts';

	/**
	 * The films and series based on a book, on its page. Shows nothing while the switch
	 * is off, when no film is known and when Wikidata does not answer: a section that says
	 * "nothing here" on every book would only be in the way.
	 */
	let { asin, heading }: { asin: string; heading: 'h2' | 'h3' } = $props();

	let items = $state<Adaptation[]>([]);

	$effect(() => {
		const current = asin;
		items = [];
		getAdaptations(current)
			.then((found) => {
				if (current === asin) items = found.state === 'found' ? found.items : [];
			})
			.catch(() => {
				if (current === asin) items = [];
			});
	});
</script>

{#if items.length > 0}
	<section class="mt-9 grid gap-3">
		<div class="grid gap-1">
			<svelte:element this={heading} class="title-section">{t('adaptations.title')}</svelte:element>
			<p class="max-w-prose text-sm text-fg-muted">{t('adaptations.help')}</p>
		</div>
		<ul class="divide-y divide-border rounded-panel border border-border bg-surface-raised">
			{#each items as item (item.id)}
				{@const actions = adaptationActions(item.links)}
				<li class="grid gap-0.5 px-4 py-3 text-sm wrap-anywhere">
					<p class="font-semibold">
						{adaptationName(item, i18n.locale)}{item.year ? ` (${item.year})` : ''}
					</p>
					<p class="text-fg-muted">
						{t(item.kind === 'movie' ? 'adaptations.movie' : 'adaptations.series')} · {t(
							item.via === 'work' ? 'adaptations.viaWork' : 'adaptations.viaSeries'
						)}
					</p>
					<div class="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
						{#if actions.watch}
							<a
								href={actions.watch}
								target="_blank"
								rel="external noreferrer"
								class="inline-flex w-fit items-center gap-1 font-semibold link"
							>
								<Play class="size-3" aria-hidden="true" />
								{t('adaptations.watch')}
							</a>
						{:else if actions.waiting}
							<span class="text-fg-muted">{t('adaptations.waiting')}</span>
						{:else if actions.request}
							<a
								href={actions.request}
								target="_blank"
								rel="external noreferrer"
								class="inline-flex w-fit items-center gap-1 font-semibold link"
							>
								{t('adaptations.request')}
								<ExternalLink class="size-3" aria-hidden="true" />
							</a>
						{/if}
						{#if actions.filmarr}
							<a
								href={actions.filmarr}
								target="_blank"
								rel="external noreferrer"
								class="inline-flex w-fit items-center gap-1 link"
							>
								{t('adaptations.filmarr')}
								<ExternalLink class="size-3" aria-hidden="true" />
							</a>
						{/if}
						<a
							href={item.url}
							target="_blank"
							rel="external noreferrer"
							class="inline-flex w-fit items-center gap-1 link"
						>
							{t('adaptations.source')}
							<ExternalLink class="size-3" aria-hidden="true" />
						</a>
					</div>
				</li>
			{/each}
		</ul>
	</section>
{/if}
