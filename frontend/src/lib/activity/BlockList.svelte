<script lang="ts">
	import { resolve } from '$app/paths';
	import { unblock, type Block } from '#lib/api/blocklist.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { formatDateTime, formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';

	let {
		blocks,
		showBook = true,
		onchange
	}: {
		blocks: Block[];
		/** Name the book and link the wish (off on the wish's own page). */
		showBook?: boolean;
		/** A block was lifted. */
		onchange: () => void;
	} = $props();

	let busy = $state<number | null>(null);
	let problems = $state<Record<number, string>>({});

	function actorOf(block: Block): string {
		if (block.created_by.startsWith('user:')) return block.created_by.slice(5);
		return t('history.actor.system');
	}

	async function lift(block: Block): Promise<void> {
		busy = block.id;
		delete problems[block.id];
		try {
			await unblock(block.id);
			onchange();
		} catch (cause) {
			problems[block.id] = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = null;
		}
	}
</script>

<ul class="divide-y divide-border rounded-lg border border-border bg-surface-raised">
	{#each blocks as block (block.id)}
		<li class="grid gap-1 px-4 py-3 text-sm">
			<div class="flex flex-wrap items-start justify-between gap-2">
				<p class="min-w-0 flex-1 basis-64 font-medium break-words">{block.title}</p>
				<button
					type="button"
					onclick={() => lift(block)}
					disabled={busy !== null}
					class="rounded-md border border-border px-2 py-0.5 text-xs hover:bg-surface-sunken disabled:opacity-50"
				>
					{t('blocklist.unblock')}
				</button>
			</div>
			{#if showBook && block.book_title}
				{#if block.wish_id !== null}
					<a
						href={resolve('/wishes/[id]', { id: String(block.wish_id) })}
						class="justify-self-start link"
					>
						{block.book_title}
					</a>
				{:else}
					<p>{block.book_title}</p>
				{/if}
			{/if}
			<p class="text-warn">{block.reason}</p>
			<p class="text-xs text-fg-muted">
				{block.indexer_name} ·
				<time datetime={block.created_at} title={formatDateTime(block.created_at, i18n.locale)}>
					{formatRelative(block.created_at, i18n.locale)}
				</time>
				· {actorOf(block)}
			</p>
			{#if problems[block.id]}
				<p class="text-danger" role="alert">{problems[block.id]}</p>
			{/if}
		</li>
	{/each}
</ul>
