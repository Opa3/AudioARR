<script lang="ts">
	import MamStatusPanel from '#lib/mam/MamStatusPanel.svelte';
	import SectionForm from '#lib/settings/SectionForm.svelte';
	import { myanonamouse } from '#lib/settings/sections.ts';
</script>

<MamStatusPanel />
<SectionForm def={myanonamouse} />
