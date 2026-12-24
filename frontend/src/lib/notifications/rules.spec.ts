import { describe, expect, it } from 'vitest';
import { adminChannels, messageGroups } from '#lib/api/notifications.ts';
import { hasMessage } from '#lib/i18n/translate.ts';
import {
	changedChannels,
	channelLabel,
	inOrder,
	recipientOf,
	rulesOf,
	toggled,
	type Rules
} from './rules.ts';

function rules(changes: Partial<Rules> = {}): Rules {
	const channel = { enabled: true, groups: ['error', 'service'] };
	const settings = Object.fromEntries(adminChannels.map((name) => [name, channel]));
	return { ...rulesOf(settings as unknown as Parameters<typeof rulesOf>[0]), ...changes };
}

describe('what goes where', () => {
	it('keeps the groups in the order of the page', () => {
		expect(inOrder(['activity', 'available', 'error'])).toEqual(['available', 'error', 'activity']);
		expect(rules().ntfy).toEqual(['service', 'error']);
	});

	it('switches one group of one channel', () => {
		const saved = rules();

		const on = toggled(saved, 'admin_push', 'available');
		const off = toggled(on, 'admin_push', 'error');

		expect(on.admin_push).toEqual(['available', 'service', 'error']);
		expect(off.admin_push).toEqual(['available', 'service']);
		expect(off.ntfy).toEqual(['service', 'error']);
		expect(saved.admin_push).toEqual(['service', 'error']);
	});

	it('finds the channels to save', () => {
		const saved = rules();
		const back = toggled(toggled(saved, 'ntfy', 'activity'), 'ntfy', 'activity');

		expect(changedChannels(saved, back)).toEqual([]);
		expect(changedChannels(saved, toggled(back, 'email', 'activity'))).toEqual(['email']);
	});

	it('has a name for every channel and group', () => {
		for (const channel of adminChannels) expect(hasMessage(channelLabel[channel])).toBe(true);
		for (const group of messageGroups) {
			expect(hasMessage(`adminMessages.${group}`)).toBe(true);
			expect(hasMessage(`adminMessages.${group}.hint`)).toBe(true);
		}
	});
});

describe('who got a message', () => {
	it('tells the admins, their devices and single people apart', () => {
		expect(recipientOf('admins')).toEqual({ admins: true, login: null });
		expect(recipientOf('admins:alex:3')).toEqual({ admins: true, login: 'alex' });
		expect(recipientOf('sam:7')).toEqual({ admins: false, login: 'sam' });
		expect(recipientOf('sam')).toEqual({ admins: false, login: 'sam' });
	});
});
