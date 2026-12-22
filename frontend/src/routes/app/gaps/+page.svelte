<script lang="ts">
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { t } from '#lib/i18n/index.svelte.ts';
	import GapsBoard from '#lib/library/GapsBoard.svelte';

	// The series of the library that are not complete (docs/bibliothek.md): everyone sees them,
	// asking for volumes needs the permissions of every request.
</script>

<PageHeader title={t('gaps.title')} />

<section class="grid max-w-4xl gap-3.5 uw:max-w-none" aria-labelledby="gaps-description">
	<h2 id="gaps-description" class="text-sm text-fg-muted">{t('gaps.description')}</h2>
	<GapsBoard area="app" />
</section>
