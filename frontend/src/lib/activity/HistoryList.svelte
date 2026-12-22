<script lang="ts">
	import { resolve } from '$app/paths';
	import type { HistoryEvent } from '#lib/api/activity.ts';
	import { formatDateTime, formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { eventLabel, eventTone, toneText } from '#lib/wishes/labels.ts';

	let { events, wishLinks = true }: { events: HistoryEvent[]; wishLinks?: boolean } = $props();

	function actorOf(event: HistoryEvent): string {
		if (event.actor.startsWith('user:')) return event.actor.slice(5);
		return t('history.actor.system');
	}
</script>

<ol class="divide-y divide-border">
	{#each events as event (event.id)}
		{@const label = eventLabel[event.event_type]}
		<li class="grid gap-0.5 px-4 py-2.5 text-sm">
			<div class="flex flex-wrap items-baseline gap-x-3">
				<span class={['font-medium', toneText[eventTone(event.event_type)]]}>
					{label ? t(label) : event.event_type}
				</span>
				<time
					datetime={event.occurred_at}
					title={formatDateTime(event.occurred_at, i18n.locale)}
					class="text-xs text-fg-muted"
				>
					{formatRelative(event.occurred_at, i18n.locale)}
				</time>
				<span class="text-xs text-fg-muted">{actorOf(event)}</span>
			</div>
			{#if event.message}
				<p>{event.message}</p>
			{/if}
			{#if wishLinks && event.wish_id !== null}
				<a href={resolve('/wishes/[id]', { id: String(event.wish_id) })} class="text-xs link">
					{t('history.toWish')}
				</a>
			{/if}
		</li>
	{/each}
</ol>
