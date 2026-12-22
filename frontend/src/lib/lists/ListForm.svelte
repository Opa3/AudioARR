<script lang="ts">
	import {
		AUDIBLE_MARKETPLACES,
		LIST_SOURCES,
		createList,
		draftOfList,
		hardcoverLists,
		newListDraft,
		testList,
		updateList,
		type HardcoverListChoice,
		type ImportList,
		type ListDraft,
		type ListTest
	} from '#lib/api/lists.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { listQualityProfiles, type QualityProfile } from '#lib/api/qualityProfiles.ts';
	import { listUsers, type PortalUser } from '#lib/api/users.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { onMount } from 'svelte';
	import { sourceLabel } from './labels';

	/**
	 * Connect a list or change one (UP-20). `admin`: the admin area, where the person of the
	 * list and the quality profile can be chosen. Source, person and "only new" stay as they
	 * were once the list exists.
	 */
	let {
		list = null,
		admin,
		onsaved,
		oncancel
	}: {
		list?: ImportList | null;
		admin: boolean;
		onsaved: (list: ImportList) => void;
		oncancel: () => void;
	} = $props();

	// A form for one list: it starts from that list and is not reset by later changes to it.
	// svelte-ignore state_referenced_locally
	let draft = $state<ListDraft>(list ? draftOfList(list) : newListDraft());
	const creating = $derived(list === null);
	const fetched = $derived(draft.source !== 'goodreads_export');

	let users = $state<PortalUser[]>([]);
	let profiles = $state<QualityProfile[]>([]);
	let saving = $state(false);
	let testing = $state(false);
	let problem = $state<string | null>(null);
	let test = $state<ListTest | null>(null);
	let hardcoverChoices = $state<HardcoverListChoice[] | null>(null);
	let loadingChoices = $state(false);

	onMount(async () => {
		if (!admin) return;
		// Both lists only help: without them the list is the own one with the default profile.
		const [people, found] = await Promise.allSettled([listUsers(), listQualityProfiles()]);
		if (people.status === 'fulfilled') users = people.value;
		if (found.status === 'fulfilled') profiles = found.value;
	});

	const valid = $derived.by(() => {
		if (!draft.name.trim()) return false;
		if (draft.source === 'goodreads') return creating ? !!draft.goodreads_link.trim() : true;
		return true;
	});

	async function save(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		if (!valid || saving) return;
		saving = true;
		problem = null;
		try {
			const saved = list ? await updateList(list.id, draft) : await createList(draft);
			onsaved(saved);
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			saving = false;
		}
	}

	async function runTest(): Promise<void> {
		testing = true;
		test = null;
		problem = null;
		try {
			test = await testList(draft);
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			testing = false;
		}
	}

	async function loadChoices(): Promise<void> {
		loadingChoices = true;
		problem = null;
		try {
			hardcoverChoices = await hardcoverLists(draft.hardcover_token.trim() || null, list?.id);
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		} finally {
			loadingChoices = false;
		}
	}

	function chooseHardcoverList(value: string): void {
		const id = value === '' ? null : Number(value);
		draft.hardcover_list_id = id;
		draft.hardcover_list_name =
			id === null
				? null
				: (hardcoverChoices?.find((choice) => choice.id === id)?.name ?? draft.hardcover_list_name);
	}

	const inputClass = 'rounded-md border border-border bg-surface px-3 py-1.5 text-sm text-fg';
	const helpClass = 'text-xs text-fg-muted';
</script>

<form onsubmit={save} class="grid gap-4 rounded-lg border border-border bg-surface-raised p-4">
	<h2 class="font-semibold">{list ? list.name : t('lists.new')}</h2>

	<div class="grid gap-4 sm:grid-cols-2">
		<label class="grid gap-1 text-sm">
			{t('lists.field.name')}
			<input bind:value={draft.name} required maxlength="100" class={inputClass} />
		</label>
		{#if creating}
			<label class="grid gap-1 text-sm">
				{t('lists.field.source')}
				<select bind:value={draft.source} class={inputClass}>
					{#each LIST_SOURCES as source (source)}
						<option value={source}>{t(sourceLabel(source))}</option>
					{/each}
				</select>
			</label>
		{/if}
		{#if creating && admin}
			<label class="grid gap-1 text-sm sm:col-span-2">
				{t('lists.field.owner')}
				<select bind:value={draft.owner} class={inputClass}>
					<option value="">{t('lists.field.ownerSelf')}</option>
					{#each users as person (person.id)}
						<option value={person.login}>
							{person.display_name ? `${person.display_name} (${person.login})` : person.login}
						</option>
					{/each}
				</select>
				<span class={helpClass}>{t('lists.field.ownerHelp')}</span>
			</label>
		{/if}
	</div>

	{#if draft.source === 'goodreads'}
		<div class="grid gap-4 sm:grid-cols-[2fr_1fr]">
			<label class="grid gap-1 text-sm">
				{t('lists.goodreads.link')}
				<input
					bind:value={draft.goodreads_link}
					required={creating}
					placeholder="https://www.goodreads.com/review/list/…"
					class={inputClass}
				/>
				<span class={helpClass}>{t('lists.goodreads.linkHelp')}</span>
				{#if list?.goodreads?.has_key}
					<span class={helpClass}>{t('lists.goodreads.keySet')}</span>
				{/if}
			</label>
			<label class="grid content-start gap-1 text-sm">
				{t('lists.goodreads.shelf')}
				<input bind:value={draft.goodreads_shelf} placeholder="to-read" class={inputClass} />
				<span class={helpClass}>{t('lists.goodreads.shelfHelp')}</span>
			</label>
		</div>
		<p class={helpClass}>{t('lists.goodreads.limit')}</p>
	{:else if draft.source === 'hardcover'}
		<div class="grid gap-4 sm:grid-cols-2">
			<label class="grid gap-1 text-sm">
				{t('lists.hardcover.status')}
				<select bind:value={draft.hardcover_status} class={inputClass}>
					<option value={1}>{t('lists.hardcover.status.1')}</option>
					<option value={2}>{t('lists.hardcover.status.2')}</option>
				</select>
			</label>
			<div class="grid content-start gap-1 text-sm">
				<label for="hardcover-list">{t('lists.hardcover.list')}</label>
				<div class="flex gap-2">
					<select
						id="hardcover-list"
						value={draft.hardcover_list_id === null ? '' : String(draft.hardcover_list_id)}
						onchange={(event) => chooseHardcoverList(event.currentTarget.value)}
						class={[inputClass, 'min-w-0 flex-1']}
					>
						<option value="">{t('lists.hardcover.noList')}</option>
						{#if draft.hardcover_list_id !== null && !hardcoverChoices?.some((choice) => choice.id === draft.hardcover_list_id)}
							<option value={String(draft.hardcover_list_id)}>
								{draft.hardcover_list_name ?? draft.hardcover_list_id}
							</option>
						{/if}
						{#each hardcoverChoices ?? [] as choice (choice.id)}
							<option value={String(choice.id)}>{choice.name} ({choice.books_count})</option>
						{/each}
					</select>
					<button
						type="button"
						onclick={loadChoices}
						disabled={loadingChoices}
						class="rounded-md border border-border px-3 py-1.5 text-sm whitespace-nowrap hover:bg-surface-sunken disabled:opacity-50"
					>
						{t('lists.hardcover.loadLists')}
					</button>
				</div>
			</div>
			<label class="grid gap-1 text-sm sm:col-span-2">
				{t('lists.hardcover.token')}
				<input
					type="password"
					bind:value={draft.hardcover_token}
					autocomplete="off"
					class={inputClass}
				/>
				<span class={helpClass}>
					{list?.hardcover?.has_token
						? t('lists.hardcover.tokenSet')
						: t('lists.hardcover.tokenHelp')}
				</span>
			</label>
		</div>
	{:else if draft.source === 'goodreads_export'}
		<label class="grid max-w-xs gap-1 text-sm">
			{t('lists.export.shelf')}
			<input bind:value={draft.export_shelf} placeholder="to-read" class={inputClass} />
		</label>
		<p class={helpClass}>{t('lists.export.help')}</p>
	{:else if draft.source === 'audible'}
		{#if creating}
			<label class="grid max-w-xs gap-1 text-sm">
				{t('lists.audible.marketplace')}
				<select bind:value={draft.audible_marketplace} class={inputClass}>
					{#each AUDIBLE_MARKETPLACES as marketplace (marketplace)}
						<option value={marketplace}>{t(`lists.audible.marketplace.${marketplace}`)}</option>
					{/each}
				</select>
			</label>
			<p class={helpClass}>{t('lists.audible.help')}</p>
		{/if}
	{/if}

	<div class="grid gap-4 sm:grid-cols-2">
		<label class="grid gap-1 text-sm">
			{t('lists.field.action')}
			<select bind:value={draft.action} class={inputClass}>
				<option value="request">{t('lists.action.request')}</option>
				<option value="watch">{t('lists.action.watch')}</option>
			</select>
		</label>
		<label class="grid gap-1 text-sm">
			{t('lists.field.language')}
			<select bind:value={draft.language} class={inputClass}>
				<option value="">{t('lists.field.languageDefault')}</option>
				<option value="de">{t('settings.language.de')}</option>
				<option value="en">{t('settings.language.en')}</option>
			</select>
		</label>
		{#if admin && profiles.length > 0}
			<label class="grid gap-1 text-sm">
				{t('lists.field.profile')}
				<select
					value={draft.quality_profile_id === null ? '' : String(draft.quality_profile_id)}
					onchange={(event) =>
						(draft.quality_profile_id =
							event.currentTarget.value === '' ? null : Number(event.currentTarget.value))}
					class={inputClass}
				>
					<option value="">{t('lists.field.profileDefault')}</option>
					{#each profiles as profile (profile.id)}
						<option value={String(profile.id)}>{profile.name}</option>
					{/each}
				</select>
			</label>
		{/if}
		{#if fetched}
			<label class="grid gap-1 text-sm">
				{t('lists.field.interval')}
				<input
					type="number"
					min="1"
					max="168"
					bind:value={draft.interval_hours}
					class={[inputClass, 'w-28']}
				/>
			</label>
		{/if}
	</div>

	<div class="grid gap-2 text-sm">
		{#if fetched}
			<label class="inline-flex items-center gap-2">
				<input type="checkbox" bind:checked={draft.enabled} class="size-4 accent-accent" />
				{t('lists.field.enabled')}
			</label>
		{/if}
		{#if creating}
			<label class="inline-flex items-start gap-2">
				<input type="checkbox" bind:checked={draft.only_new} class="mt-0.5 size-4 accent-accent" />
				<span>
					{t('lists.field.onlyNew')}
					<span class="block {helpClass}">{t('lists.field.onlyNewHelp')}</span>
				</span>
			</label>
		{/if}
	</div>

	<div aria-live="polite" class="grid gap-1 text-sm">
		{#if problem}
			<p class="text-danger" role="alert">{problem}</p>
		{:else if test}
			<p class={test.ok ? 'text-ok' : 'text-danger'}>
				{test.sample.length > 0
					? t('lists.testOk', { message: test.message, sample: test.sample.join(' · ') })
					: test.message}
			</p>
		{/if}
	</div>

	<div class="flex flex-wrap gap-2">
		<button
			type="submit"
			disabled={!valid || saving}
			class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50"
		>
			{t('lists.save')}
		</button>
		{#if fetched && creating && draft.source !== 'audible'}
			<button
				type="button"
				onclick={runTest}
				disabled={!valid || testing}
				class="rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken disabled:opacity-50"
			>
				{t('lists.test')}
			</button>
		{/if}
		<button
			type="button"
			onclick={oncancel}
			class="rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken"
		>
			{t('lists.cancel')}
		</button>
	</div>
</form>
