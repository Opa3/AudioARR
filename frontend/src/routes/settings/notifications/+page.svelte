<script lang="ts">
	import { resolve } from '$app/paths';
	import { t } from '#lib/i18n/index.svelte.ts';
	import AdminDevices from '#lib/notifications/AdminDevices.svelte';
	import DeliveryList from '#lib/notifications/DeliveryList.svelte';
	import RulesCard from '#lib/notifications/RulesCard.svelte';
	import SummaryNow from '#lib/notifications/SummaryNow.svelte';
	import SectionForm from '#lib/settings/SectionForm.svelte';
	import {
		adminPush,
		email,
		matrix,
		notifications,
		ntfy,
		webhook
	} from '#lib/settings/sections.ts';

	/** Counts summaries sent by hand, so the list below shows them right away. */
	let sent = $state(0);
	/** Counts saved channels: the card with the choice says which ones are off. */
	let channels = $state(0);
	const channelSaved = () => (channels += 1);
</script>

<p class="mb-4 text-sm">
	<a href={resolve('/app/profile/notifications')} class="link">
		{t('personal.ownLink')}
	</a>
</p>
<RulesCard refresh={channels} />
<SectionForm def={adminPush} onsaved={channelSaved}>
	<AdminDevices />
</SectionForm>
<SectionForm def={email} onsaved={channelSaved} />
<SectionForm def={matrix} onsaved={channelSaved} />
<SectionForm def={ntfy} onsaved={channelSaved} />
<SectionForm def={webhook} onsaved={channelSaved} />
<SectionForm def={notifications} />
<SummaryNow onsent={() => (sent += 1)} />
{#key sent}
	<DeliveryList />
{/key}
