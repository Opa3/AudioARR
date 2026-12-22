/** The colour behind a person's initial: the same for the same name on every page. */
const tones = ['bg-person-1', 'bg-person-2', 'bg-person-3', 'bg-person-4'] as const;

export function personTone(name: string): string {
	let sum = 0;
	for (const char of name.trim().toLowerCase()) {
		sum = (sum * 31 + (char.codePointAt(0) ?? 0)) % 9973;
	}
	return tones[sum % tones.length];
}
