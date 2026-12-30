<script lang="ts">
	import { getHermesStatus, type HermesStatus } from '#lib/api/hermes.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import HermesSetup from '#lib/hermes/HermesSetup.svelte';
	import HermesTools from '#lib/hermes/HermesTools.svelte';
	import { t } from '#lib/i18n/index.svelte.ts';
	import SectionForm from '#lib/settings/SectionForm.svelte';
	import { hermes } from '#lib/settings/sections.ts';
	import { onMount } from 'svelte';

	// The settings come first, then what the agent can do with them, then what to enter in Hermes.
	let status = $state<HermesStatus | null>(null);
	let problem = $state<string | null>(null);

	async function load(): Promise<void> {
		try {
			status = await getHermesStatus();
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	onMount(load);
</script>

<div class="uw-side-by-side grid grid-cols-1 gap-6">
	<SectionForm def={hermes} />
	{#if status}
		<HermesTools tools={status.tools} />
	{/if}
	<HermesSetup bind:status {problem} />
</div>
