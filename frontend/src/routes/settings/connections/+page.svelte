<script lang="ts">
	import { setDashboardSwitch } from '#lib/dashboard/switch.svelte.ts';
	import SectionForm from '#lib/settings/SectionForm.svelte';
	import TakeOver from '#lib/settings/TakeOver.svelte';
	import { checkUpdates } from '#lib/updates/hint.svelte.ts';
	import {
		audiobookshelf,
		dashboard,
		filmarr,
		prowlarr,
		qbittorrent,
		sabnzbd,
		settingsSearch,
		updates
	} from '#lib/settings/sections.ts';

	// The forms of the download services read their values when they appear: taking over new
	// ones starts them anew.
	let taken = $state(0);
</script>

{#key taken}
	<SectionForm def={prowlarr} />
	<SectionForm def={qbittorrent} />
	<SectionForm def={sabnzbd} />
{/key}
<SectionForm def={audiobookshelf} />
<SectionForm def={filmarr} />
<TakeOver ontaken={() => taken++} />
<!-- The switch of the page "Gesamtübersicht" sits below the sister app it reads. -->
<SectionForm def={dashboard} onsaved={(saved) => setDashboardSwitch(saved.enabled === true)} />
<!-- The search across both apps follows the same connection. -->
<SectionForm def={settingsSearch} />
<!-- The hint for new versions asks GitHub, so it sits among the connections. -->
<SectionForm def={updates} onsaved={() => void checkUpdates()} />
