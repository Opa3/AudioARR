import {
	adminChannels,
	messageGroups,
	type AdminChannel,
	type MessageGroup
} from '#lib/api/notifications.ts';
import type { AllSettings } from '#lib/api/settings.ts';
import type { MessageKey } from '#lib/i18n/translate.ts';

/*
 * Which channel tells the admins what, kept apart from the card so it can be tested on its own.
 */

/** What each channel reports. */
export type Rules = Record<AdminChannel, MessageGroup[]>;

/** The groups in the order of the page (and of the backend). */
export function inOrder(chosen: Iterable<MessageGroup>): MessageGroup[] {
	const set = new Set(chosen);
	return messageGroups.filter((group) => set.has(group));
}

export function rulesOf(settings: Pick<AllSettings, AdminChannel>): Rules {
	return Object.fromEntries(
		adminChannels.map((channel) => [channel, inOrder(settings[channel].groups)])
	) as Rules;
}

export function toggled(rules: Rules, channel: AdminChannel, group: MessageGroup): Rules {
	const chosen = new Set(rules[channel]);
	if (!chosen.delete(group)) chosen.add(group);
	return { ...rules, [channel]: inOrder(chosen) };
}

/** The channels whose groups differ from the saved ones. */
export function changedChannels(saved: Rules, current: Rules): AdminChannel[] {
	return adminChannels.filter((channel) => saved[channel].join() !== current[channel].join());
}

export const channelLabel: Record<AdminChannel, MessageKey> = {
	admin_push: 'adminMessages.channel.push',
	email: 'adminMessages.channel.email',
	matrix: 'adminMessages.channel.matrix',
	ntfy: 'adminMessages.channel.ntfy',
	webhook: 'adminMessages.channel.webhook'
};

/** Who got a message: one person, or the admins (over Web Push the device of one of them). */
export function recipientOf(
	recipient: string
): { admins: false; login: string } | { admins: true; login: string | null } {
	const [first, second] = recipient.split(':');
	if (first !== 'admins') return { admins: false, login: first };
	return { admins: true, login: second ?? null };
}
