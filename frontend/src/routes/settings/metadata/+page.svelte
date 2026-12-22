<script lang="ts">
	import { ApiError } from '#lib/api/client.ts';
	import { testAudible, type ConnectionCheck } from '#lib/api/settings.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import SectionForm from '#lib/settings/SectionForm.svelte';
	import TestResult from '#lib/settings/TestResult.svelte';
	import { adaptations, hardcover } from '#lib/settings/sections.ts';

	let check = $state<ConnectionCheck | null>(null);
	let testing = $state(false);
	let requestError = $state('');

	async function runTest(): Promise<void> {
		testing = true;
		check = null;
		requestError = '';
		try {
			check = await testAudible();
		} catch (cause) {
			requestError =
				cause instanceof ApiError && cause.status !== null
					? t('error.http', { status: cause.status })
					: t('error.network');
		} finally {
			testing = false;
		}
	}
</script>

<section class="rounded-lg border border-border bg-surface-raised" aria-labelledby="audible-title">
	<header class="border-b border-border px-4 py-3">
		<h2 id="audible-title" class="font-semibold">{t('settings.audible.title')}</h2>
		<p class="mt-0.5 text-sm text-fg-muted">{t('settings.audible.description')}</p>
	</header>
	<div class="grid gap-4 px-4 py-4">
		{#if check}
			<TestResult {check} labelOf={(name) => name} />
		{/if}
		<div class="flex flex-wrap items-center gap-2">
			<button
				type="button"
				onclick={runTest}
				disabled={testing}
				class="rounded-md border border-border px-3 py-1.5 text-sm font-medium hover:bg-surface-sunken disabled:opacity-50"
			>
				{testing ? t('settings.testing') : t('settings.test')}
			</button>
			{#if requestError}
				<p class="text-sm text-danger" role="alert">{requestError}</p>
			{/if}
		</div>
	</div>
</section>

<SectionForm def={hardcover} />

<SectionForm def={adaptations} />
