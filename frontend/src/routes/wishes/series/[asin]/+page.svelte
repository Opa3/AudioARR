<script lang="ts">
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { can } from '#lib/api/auth.ts';
	import { getSeriesPreview, type CatalogHit, type SeriesPreview } from '#lib/api/catalog.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { createWish } from '#lib/api/wishes.ts';
	import LanguageBadge from '#lib/components/LanguageBadge.svelte';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { t } from '#lib/i18n/index.svelte.ts';
	import CatalogHitCard from '#lib/wishes/CatalogHitCard.svelte';
	import WishRefBadge from '#lib/wishes/WishRefBadge.svelte';
	import { forWhom, onBehalf } from '#lib/wishes/onBehalf.svelte.ts';
	import { ArrowLeft } from '@lucide/svelte';

	const asin = $derived(page.params.asin ?? '');
	// Chosen on the wishes page: wish on behalf of someone (AP-181).
	const behalf = $derived(
		can(page.data.auth?.user, 'manage_requests') ? forWhom() : ({} as ReturnType<typeof forWhom>)
	);

	let preview = $state<SeriesPreview | null>(null);
	let loadProblem = $state<string | null>(null);
	let busy = $state(false);
	let problem = $state<string | null>(null);
	let wishing = $state<string | null>(null);
	let hitProblems = $state<Record<string, string>>({});

	async function load(): Promise<void> {
		loadProblem = null;
		try {
			preview = await getSeriesPreview(asin, null);
		} catch (cause) {
			loadProblem = problemOf(cause).message ?? t('error.network');
		}
	}

	$effect(() => {
		void asin;
		preview = null;
		void load();
	});

	async function wishSeries(): Promise<void> {
		if (!preview) return;
		busy = true;
		problem = null;
		try {
			await createWish({ series_asin: preview.asin, ...behalf });
			await load();
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}

	async function wishVolume(hit: CatalogHit, pin: boolean): Promise<void> {
		wishing = hit.asin;
		delete hitProblems[hit.asin];
		try {
			const created = await createWish({ edition_asin: hit.asin, pin_edition: pin, ...behalf });
			hit.wish = { id: created.id, status: created.status };
			if (preview && preview.missing > 0) preview.missing -= 1;
		} catch (cause) {
			hitProblems[hit.asin] = problemOf(cause).message ?? t('error.network');
		} finally {
			wishing = null;
		}
	}

	const owned = $derived(preview?.volumes.filter((hit) => hit.owned).length ?? 0);
</script>

<p class="mb-2">
	<a
		href={resolve('/wishes')}
		onclick={(event) => {
			if (history.length > 1) {
				event.preventDefault();
				history.back();
			}
		}}
		class="inline-flex items-center gap-1 text-sm text-fg-muted hover:text-fg"
	>
		<ArrowLeft class="size-4" aria-hidden="true" />
		{t('common.back')}
	</a>
</p>

{#if loadProblem}
	<PageHeader title={t('series.title')} />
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
{:else if !preview}
	<PageHeader title={t('series.title')} />
	<p class="text-fg-muted">{t('common.loading')}</p>
{:else}
	<PageHeader title={preview.name}>
		{#snippet badge()}<LanguageBadge language={preview?.language} />{/snippet}
	</PageHeader>
	<div class="grid max-w-4xl grid-cols-1 gap-4 uw:max-w-none" data-page="detail">
		{#if behalf.requested_for}
			<p class="text-sm text-fg-muted">
				{t('wishes.onBehalf.help', { name: onBehalf.login })}
			</p>
		{/if}
		<section
			class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface-raised px-4 py-3"
		>
			<div class="grid gap-0.5 text-sm">
				<p>
					{t('series.summary', { volumes: preview.volumes.length, owned })}
					{#if preview.language}· {t(`settings.language.${preview.language}`)}{/if}
				</p>
				<p class="text-fg-muted">{t('series.missing', { count: preview.missing })}</p>
			</div>
			{#if preview.wish}
				<WishRefBadge wish={preview.wish}>{t('series.wished')}</WishRefBadge>
			{:else}
				<button
					type="button"
					onclick={wishSeries}
					disabled={busy || preview.missing === 0}
					class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50"
				>
					{t('series.wish', { count: preview.missing })}
				</button>
			{/if}
			{#if problem}
				<p class="w-full text-sm text-danger" role="alert">{problem}</p>
			{/if}
			<p class="w-full text-sm text-fg-muted">{t('series.help')}</p>
		</section>

		<div class="divide-y divide-border rounded-lg border border-border bg-surface-raised">
			{#each preview.volumes as hit (hit.asin)}
				{@const own = hit.series.find((series) => series.asin === preview?.asin)}
				<CatalogHitCard
					{hit}
					position={own?.position ?? null}
					seriesLinks={false}
					busy={wishing === hit.asin}
					problem={hitProblems[hit.asin] ?? null}
					onwish={(pin) => wishVolume(hit, pin)}
				/>
			{/each}
		</div>
	</div>
{/if}
