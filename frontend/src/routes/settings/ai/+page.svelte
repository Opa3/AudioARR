<script lang="ts">
	import AiUsage from '#lib/ai/AiUsage.svelte';
	import SectionForm from '#lib/settings/SectionForm.svelte';
	import { ai, discoverAi, searxng } from '#lib/settings/sections.ts';
</script>

<SectionForm def={ai} />
<AiUsage />
<SectionForm def={searxng} />
<SectionForm def={discoverAi} />
