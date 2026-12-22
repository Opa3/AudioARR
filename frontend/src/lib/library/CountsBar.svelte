<script lang="ts">
	import type { Counts } from '#lib/api/library.ts';
	import { t } from '#lib/i18n/index.svelte.ts';

	let { counts }: { counts: Counts } = $props();

	const share = (part: number): string =>
		counts.books > 0 ? `${(part / counts.books) * 100}%` : '0%';
</script>

<div class="grid gap-1">
	<div
		class="flex h-1.5 overflow-hidden rounded-full bg-surface-sunken"
		role="img"
		aria-label={t('library.counts', {
			books: counts.books,
			owned: counts.owned,
			wished: counts.wished,
			missing: counts.missing
		})}
	>
		<div class="bg-ok" style:width={share(counts.owned)}></div>
		<div class="bg-info" style:width={share(counts.wished)}></div>
	</div>
	<p class="text-xs text-fg-muted">
		{t('library.counts', {
			books: counts.books,
			owned: counts.owned,
			wished: counts.wished,
			missing: counts.missing
		})}
	</p>
</div>
