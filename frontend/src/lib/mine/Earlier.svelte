<script lang="ts">
	import { wishTitle } from '#lib/api/wishes.ts';
	import { requestHref } from '#lib/app/requests.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import StateWord from '#lib/portal/StateWord.svelte';
	import Cover from '#lib/wishes/Cover.svelte';
	import type { EarlierItem } from './groups.ts';

	/**
	 * "Früher" in "Meine Hörbücher": what was ready longer ago and what ended (withdrawn, ended by
	 * an answer, not possible), newest first, each as a small row with its word. The title opens
	 * the book, which offers "Jetzt hören" for one that is there.
	 */
	let { items, list = $bindable(null) }: { items: EarlierItem[]; list?: HTMLElement | null } =
		$props();
</script>

<ul bind:this={list} class="divide-y divide-border">
	{#each items as { wish, standing } (wish.id)}
		{@const cover =
			wish.book?.cover_url ??
			wish.volumes.find((volume) => volume.book?.cover_url)?.book?.cover_url}
		<li class="flex items-center gap-3 py-2.5">
			<Cover url={cover ?? null} size="sm" />
			<div class="grid min-w-0 justify-items-start gap-0.5">
				<a href={requestHref(wish)} class="min-w-0 font-semibold wrap-break-word hover:underline">
					{#if wish.series}<span class="text-fg-muted">{t('wish.seriesPrefix')}</span>{/if}
					{wishTitle(wish)}
				</a>
				{#if standing}<StateWord {standing} />{/if}
			</div>
		</li>
	{/each}
</ul>
