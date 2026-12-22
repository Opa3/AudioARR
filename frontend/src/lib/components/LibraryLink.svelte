<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import { ExternalLink } from '@lucide/svelte';

	/** "Open in Audiobookshelf" (AP-191), in a new tab. */
	let { href }: { href: string } = $props();
</script>

<a
	{href}
	target="_blank"
	rel="external noopener noreferrer"
	class="inline-flex items-center gap-1 rounded-md border border-border px-2 py-0.5 text-sm font-medium whitespace-nowrap hover:bg-surface-sunken"
>
	<ExternalLink class="size-3.5" aria-hidden="true" />
	{t('request.openInLibrary')}
</a>
