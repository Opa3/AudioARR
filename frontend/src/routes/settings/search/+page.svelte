<script lang="ts">
	import SectionForm from '#lib/settings/SectionForm.svelte';
	import { downloads, search, upgrades } from '#lib/settings/sections.ts';
</script>

<SectionForm def={search} />
<SectionForm def={upgrades} />
<SectionForm def={downloads} />
