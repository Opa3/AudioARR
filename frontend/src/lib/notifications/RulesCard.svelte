<script lang="ts">
	import {
		adminChannels,
		messageGroups,
		type AdminChannel,
		type MessageGroup
	} from '#lib/api/notifications.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { getSettings, updateSection } from '#lib/api/settings.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { changedChannels, channelLabel, rulesOf, toggled, type Rules } from './rules.ts';

	/**
	 * Which channel tells the admins what: a row per kind of message, a column per channel.
	 * Saved per channel in its settings section (`groups`).
	 */
	let {
		refresh = 0
	}: {
		/** Counts up when a channel was saved elsewhere on the page. */
		refresh?: number;
	} = $props();

	let enabled = $state<Record<AdminChannel, boolean> | null>(null);
	let saved = $state<Rules | null>(null);
	let current = $state<Rules | null>(null);
	const changed = $derived(saved && current ? changedChannels(saved, current) : []);

	let saving = $state(false);
	let justSaved = $state(false);
	let problem = $state<string | null>(null);

	async function load(): Promise<void> {
		try {
			const settings = await getSettings();
			enabled = Object.fromEntries(
				adminChannels.map((channel) => [channel, settings[channel].enabled])
			) as Record<AdminChannel, boolean>;
			saved = rulesOf(settings);
			// What was changed here and not saved yet stays when a channel is switched on.
			current ??= saved;
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	$effect(() => {
		void refresh;
		void load();
	});

	function toggle(channel: AdminChannel, group: MessageGroup): void {
		if (!current) return;
		current = toggled(current, channel, group);
		justSaved = false;
	}

	async function save(): Promise<void> {
		if (!current || !saved || changed.length === 0 || saving) return;
		saving = true;
		problem = null;
		try {
			for (const channel of changed) {
				const section = await updateSection(channel, { groups: [...current[channel]] });
				saved = { ...saved, [channel]: section.groups };
			}
			justSaved = true;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			saving = false;
		}
	}
</script>

{#snippet box(channel: AdminChannel, group: MessageGroup, labelled: boolean)}
	<input
		type="checkbox"
		checked={current?.[channel].includes(group) ?? false}
		onchange={() => toggle(channel, group)}
		aria-label={labelled
			? undefined
			: t('adminMessages.choose', {
					group: t(`adminMessages.${group}`),
					channel: t(channelLabel[channel])
				})}
		class="size-4 shrink-0 accent-accent"
	/>
{/snippet}

<section
	class="rounded-lg border border-border bg-surface-raised"
	aria-labelledby="message-rules-title"
>
	<header class="border-b border-border px-4 py-3">
		<h2 id="message-rules-title" class="font-semibold">{t('adminMessages.title')}</h2>
		<p class="mt-0.5 text-sm text-fg-muted">{t('adminMessages.text')}</p>
	</header>

	{#if enabled && current}
		{@const on = enabled}
		<!-- Wide screens: a row per kind of message, a column per channel. -->
		<table class="hidden w-full text-left text-sm md:table">
			<thead class="bg-surface-sunken text-fg-muted">
				<tr>
					<th scope="col" class="px-4 py-2 font-medium">{t('adminMessages.group')}</th>
					{#each adminChannels as channel (channel)}
						<th scope="col" class="px-2 py-2 text-center font-medium last:pr-4">
							{t(channelLabel[channel])}
							{#if !on[channel]}
								<span class="block text-xs font-normal">{t('adminMessages.off')}</span>
							{/if}
						</th>
					{/each}
				</tr>
			</thead>
			<tbody class="divide-y divide-border">
				{#each messageGroups as group (group)}
					<tr>
						<th scope="row" class="px-4 py-2 font-normal">
							<span class="block font-medium">{t(`adminMessages.${group}`)}</span>
							<span class="block text-fg-muted">{t(`adminMessages.${group}.hint`)}</span>
						</th>
						{#each adminChannels as channel (channel)}
							<td class="px-2 py-2 text-center align-middle last:pr-4">
								<span class={['inline-flex', !on[channel] && 'opacity-50']}>
									{@render box(channel, group, false)}
								</span>
							</td>
						{/each}
					</tr>
				{/each}
			</tbody>
		</table>

		<!-- Phones: five columns do not fit, so every channel lists its messages. -->
		<div class="grid grid-cols-1 gap-4 px-4 py-4 md:hidden">
			{#each adminChannels as channel (channel)}
				<fieldset
					class="grid grid-cols-2 gap-x-3 gap-y-2 rounded-md border border-border px-3 py-2"
				>
					<legend class="px-1 text-sm font-semibold">
						{t(channelLabel[channel])}
						{#if !on[channel]}
							<span class="font-normal text-fg-muted">· {t('adminMessages.off')}</span>
						{/if}
					</legend>
					{#each messageGroups as group (group)}
						<label class="flex min-w-0 items-start gap-2 text-sm">
							<span class="mt-0.5 inline-flex">{@render box(channel, group, true)}</span>
							<span class="min-w-0">{t(`adminMessages.${group}`)}</span>
						</label>
					{/each}
				</fieldset>
			{/each}
		</div>

		<div class="flex flex-wrap items-center gap-2 border-t border-border px-4 py-3">
			<button
				type="button"
				onclick={save}
				disabled={changed.length === 0 || saving}
				class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50"
			>
				{saving ? t('settings.saving') : t('settings.save')}
			</button>
			{#if changed.length > 0}
				<button
					type="button"
					onclick={() => (current = saved)}
					class="rounded-md px-3 py-1.5 text-sm text-fg-muted hover:bg-surface-sunken hover:text-fg"
				>
					{t('settings.discard')}
				</button>
			{/if}
			<p class="text-sm" aria-live="polite">
				{#if problem}
					<span class="text-danger">{problem}</span>
				{:else if changed.length > 0}
					<span class="text-warn">{t('settings.unsaved')}</span>
				{:else if justSaved}
					<span class="text-ok">{t('settings.saved')}</span>
				{/if}
			</p>
		</div>
	{:else if problem}
		<div class="grid justify-items-start gap-3 px-4 py-6" role="alert">
			<p class="text-danger">{problem}</p>
			<button
				type="button"
				onclick={load}
				class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg"
			>
				{t('common.retry')}
			</button>
		</div>
	{:else}
		<p class="px-4 py-6 text-fg-muted">{t('common.loading')}</p>
	{/if}
</section>
