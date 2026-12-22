<script lang="ts">
	import HermesSetup from '#lib/hermes/HermesSetup.svelte';
	import SectionForm from '#lib/settings/SectionForm.svelte';
	import { hermes } from '#lib/settings/sections.ts';
</script>

<SectionForm def={hermes} />
<HermesSetup />
