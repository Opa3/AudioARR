<script lang="ts">
	import { problemOf } from '#lib/api/problems.ts';
	import {
		listSchedules,
		runSchedule,
		setScheduleEnabled,
		type Schedule
	} from '#lib/api/system.ts';
	import { durationParts, formatDateTime, formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { jobName } from './labels.ts';

	let { version = 0, onrun }: { version?: number; onrun?: () => void } = $props();

	let schedules = $state<Schedule[] | null>(null);
	let problem = $state<string | null>(null);
	let busy = $state<string | null>(null);

	async function load(): Promise<void> {
		try {
			schedules = await listSchedules();
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	$effect(() => {
		void version;
		void load();
	});

	async function act(schedule: Schedule, action: () => Promise<unknown>): Promise<void> {
		busy = schedule.name;
		try {
			await action();
			problem = null;
			onrun?.();
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			busy = null;
			await load();
		}
	}

	function every(seconds: number): string {
		return durationParts(seconds)
			.map((part) => t(part.key, { count: part.count }))
			.join(' ');
	}
</script>

<div class="grid min-w-0 grid-cols-[minmax(0,1fr)] gap-2">
	<h3 class="font-semibold">{t('system.schedules')}</h3>
	{#if problem}
		<p class="text-sm text-danger" role="alert">{problem}</p>
	{/if}
	{#if schedules === null && !problem}
		<p class="text-fg-muted">{t('common.loading')}</p>
	{:else if schedules}
		<div class="relative overflow-x-auto rounded-lg border border-border">
			<table class="w-full text-left text-sm">
				<thead class="bg-surface-sunken text-fg-muted">
					<tr>
						<th class="px-3 py-2 font-medium">{t('system.schedule.name')}</th>
						<th class="px-3 py-2 font-medium">{t('system.schedule.every')}</th>
						<th class="px-3 py-2 font-medium">{t('system.schedule.last')}</th>
						<th class="px-3 py-2 font-medium">{t('system.schedule.next')}</th>
						<th class="px-3 py-2 font-medium">{t('system.schedule.enabled')}</th>
						<th class="px-3 py-2"><span class="sr-only">{t('system.schedule.actions')}</span></th>
					</tr>
				</thead>
				<tbody class="divide-y divide-border">
					{#each schedules as schedule (schedule.name)}
						<tr>
							<td class="px-3 py-2">
								{jobName(schedule.name)}
								{#if schedule.active}
									<span class="ml-1 text-accent">· {t('system.schedule.active')}</span>
								{/if}
							</td>
							<td class="px-3 py-2 whitespace-nowrap">{every(schedule.interval_seconds)}</td>
							<td class="px-3 py-2 whitespace-nowrap text-fg-muted">
								{#if schedule.last_run_at}
									<time
										datetime={schedule.last_run_at}
										title={formatDateTime(schedule.last_run_at, i18n.locale)}
									>
										{formatRelative(schedule.last_run_at, i18n.locale)}
									</time>
								{:else}
									{t('system.schedule.never')}
								{/if}
							</td>
							<td class="px-3 py-2 whitespace-nowrap text-fg-muted">
								{#if !schedule.enabled}
									{t('system.schedule.off')}
								{:else if schedule.next_run_at}
									<time
										datetime={schedule.next_run_at}
										title={formatDateTime(schedule.next_run_at, i18n.locale)}
									>
										{formatRelative(schedule.next_run_at, i18n.locale)}
									</time>
								{/if}
							</td>
							<td class="px-3 py-2">
								<input
									type="checkbox"
									checked={schedule.enabled}
									disabled={busy === schedule.name}
									aria-label={t('system.schedule.enabledFor', { name: jobName(schedule.name) })}
									onchange={(event) =>
										act(schedule, () =>
											setScheduleEnabled(schedule.name, event.currentTarget.checked)
										)}
									class="size-4 accent-accent"
								/>
							</td>
							<td class="px-3 py-2 text-right">
								<button
									type="button"
									disabled={busy === schedule.name || schedule.active}
									onclick={() => act(schedule, () => runSchedule(schedule.name))}
									class="rounded-md border border-border px-2 py-1 text-xs whitespace-nowrap hover:bg-surface-sunken disabled:opacity-50"
								>
									{t('system.schedule.runNow')}
								</button>
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{/if}
</div>
