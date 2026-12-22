<script lang="ts">
	import {
		activeM4bStatuses,
		hasConversion,
		listConversions,
		startConversion,
		type Conversion
	} from '#lib/api/m4b.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import ConversionCard from './ConversionCard.svelte';

	let {
		bookId,
		inLibrary
	}: {
		bookId: number;
		/** The book is in the library: a merge may be started by hand. */
		inLibrary: boolean;
	} = $props();

	let conversions = $state<Conversion[] | null>(null);
	let loadProblem = $state<string | null>(null);
	let starting = $state(false);
	let problem = $state<string | null>(null);

	async function load(): Promise<void> {
		try {
			conversions = await listConversions({ bookId, limit: 10 });
			loadProblem = null;
		} catch (cause) {
			loadProblem = problemOf(cause).message ?? t('error.network');
		}
	}

	$effect(() => {
		void bookId;
		void load();
	});

	const working = $derived(
		(conversions ?? []).some(
			(conversion) =>
				activeM4bStatuses.includes(conversion.status) && conversion.status !== 'waiting'
		)
	);
	$effect(() => {
		if (!working) return;
		const timer = setInterval(load, 15_000);
		return () => clearInterval(timer);
	});

	const canStart = $derived(inLibrary && conversions !== null && !hasConversion(conversions));

	async function start(): Promise<void> {
		starting = true;
		problem = null;
		try {
			await startConversion(bookId);
			await load();
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			starting = false;
		}
	}
</script>

{#if loadProblem}
	<p class="text-sm text-danger" role="alert">{loadProblem}</p>
{:else if conversions !== null && (conversions.length > 0 || canStart)}
	<section id="m4b" class="grid scroll-mt-4 gap-2" aria-labelledby="m4b-title">
		<h2 id="m4b-title" class="text-lg font-semibold">{t('m4b.title')}</h2>
		{#if conversions.length > 0}
			<ul class="divide-y divide-border rounded-lg border border-border bg-surface-raised">
				{#each conversions as conversion (conversion.id)}
					<ConversionCard {conversion} onchange={load} />
				{/each}
			</ul>
		{/if}
		{#if canStart}
			<div class="flex flex-wrap items-center gap-2">
				<button
					type="button"
					onclick={start}
					disabled={starting}
					class="rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken disabled:opacity-50"
				>
					{t('m4b.start')}
				</button>
				<p class="text-xs text-fg-muted">{t('m4b.startHelp')}</p>
				{#if problem}
					<p class="text-sm text-danger" role="alert">{problem}</p>
				{/if}
			</div>
		{/if}
	</section>
{/if}
