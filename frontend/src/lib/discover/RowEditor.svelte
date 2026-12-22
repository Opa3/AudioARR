<script lang="ts">
	import {
		allRows,
		getRowSettings,
		saveRowSettings,
		type DiscoverRowKey
	} from '#lib/api/discover.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { ArrowDown, ArrowUp } from '@lucide/svelte';

	/** Admins: which rows the start page shows, in which order (settings section `discover`). */
	let {
		onsaved,
		oncancel
	}: {
		onsaved: (rows: DiscoverRowKey[]) => void;
		oncancel: () => void;
	} = $props();

	// Shown rows first in their order, hidden ones after them. The settings, not the rows of
	// the page: those leave out what the admin would not see (favourite narrators).
	let order = $state<DiscoverRowKey[] | null>(null);
	let shown = $state<Record<string, boolean>>({});
	let busy = $state(false);
	let problem = $state<string | null>(null);

	$effect(() => {
		getRowSettings().then(
			({ rows }) => {
				order = [...rows, ...allRows.filter((key) => !rows.includes(key))];
				shown = Object.fromEntries(allRows.map((key) => [key, rows.includes(key)]));
			},
			(cause: unknown) => (problem = problemOf(cause).message ?? t('error.network'))
		);
	});

	function move(index: number, by: number): void {
		const target = index + by;
		if (!order || target < 0 || target >= order.length) return;
		[order[index], order[target]] = [order[target], order[index]];
	}

	async function save(): Promise<void> {
		if (!order) return;
		busy = true;
		problem = null;
		try {
			const saved = await saveRowSettings(order.filter((key) => shown[key]));
			onsaved(saved.rows);
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = false;
		}
	}
</script>

<section
	class="grid gap-3 rounded-lg border border-border bg-surface-raised p-4"
	aria-labelledby="row-editor-title"
>
	<div class="grid gap-1">
		<h2 id="row-editor-title" class="font-semibold">{t('discover.rows.title')}</h2>
		<p class="text-sm text-fg-muted">{t('discover.rows.help')}</p>
	</div>
	<ol class="grid gap-1" aria-busy={order === null}>
		{#each order ?? [] as key, index (key)}
			{@const label = t(`discover.row.${key}`)}
			<li class="flex items-center gap-2 rounded-md border border-border px-3 py-1.5">
				<label class="flex flex-1 items-center gap-2 text-sm">
					<input
						type="checkbox"
						bind:checked={shown[key]}
						class="size-4 accent-accent"
						aria-label={t('discover.rows.show', { row: label })}
					/>
					<span class={shown[key] ? '' : 'text-fg-muted line-through'}>{label}</span>
				</label>
				<button
					type="button"
					onclick={() => move(index, -1)}
					disabled={index === 0}
					class="rounded p-1 text-fg-muted hover:bg-surface-sunken hover:text-fg disabled:opacity-30"
					aria-label={t('discover.rows.up', { row: label })}
				>
					<ArrowUp class="size-4" aria-hidden="true" />
				</button>
				<button
					type="button"
					onclick={() => move(index, 1)}
					disabled={index === (order?.length ?? 0) - 1}
					class="rounded p-1 text-fg-muted hover:bg-surface-sunken hover:text-fg disabled:opacity-30"
					aria-label={t('discover.rows.down', { row: label })}
				>
					<ArrowDown class="size-4" aria-hidden="true" />
				</button>
			</li>
		{/each}
	</ol>
	{#if problem}<p class="text-sm text-danger" role="alert">{problem}</p>{/if}
	<div class="flex justify-end gap-2">
		<button
			type="button"
			onclick={oncancel}
			class="rounded-md px-3 py-1.5 text-sm text-fg-muted hover:bg-surface-sunken hover:text-fg"
		>
			{t('discover.rows.cancel')}
		</button>
		<button
			type="button"
			onclick={save}
			disabled={busy || order === null}
			class="rounded-md bg-accent px-4 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50"
		>
			{t('discover.rows.save')}
		</button>
	</div>
</section>
