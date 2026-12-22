/** The jump box of the admin area ("Suchen oder springen"): which targets fit what was typed. */

export interface JumpTarget {
	id: string;
	label: string;
	/** Where the target belongs, shown next to it ("Einstellungen"). */
	hint?: string;
	href: string;
	/** A link that leaves the admin area and loads the page anew. */
	reload?: boolean;
}

function words(text: string): string[] {
	return text
		.toLocaleLowerCase()
		.normalize('NFKD')
		.replace(/\p{M}/gu, '')
		.split(/[^\p{L}\p{N}]+/u)
		.filter(Boolean);
}

/**
 * How well a target fits, or `null` if it does not: every typed word has to begin a word of the
 * label or of the hint. Lower is better; a label that begins with what was typed comes first,
 * a hit in the hint only last.
 */
export function fit(target: JumpTarget, query: string): number | null {
	const typed = words(query);
	if (typed.length === 0) return 0;
	const label = words(target.label);
	const hint = words(target.hint ?? '');
	let score = 0;
	for (const [index, word] of typed.entries()) {
		const inLabel = label.findIndex((part) => part.startsWith(word));
		if (inLabel !== -1) {
			score += index === 0 && inLabel === 0 ? 0 : 1;
		} else if (hint.some((part) => part.startsWith(word))) {
			score += 3;
		} else {
			return null;
		}
	}
	return score;
}

/** The targets that fit, the best first; equal ones keep their order. */
export function findTargets(targets: readonly JumpTarget[], query: string): JumpTarget[] {
	return targets
		.map((target, index) => ({ target, index, score: fit(target, query) }))
		.filter((entry): entry is { target: JumpTarget; index: number; score: number } => {
			return entry.score !== null;
		})
		.sort((a, b) => a.score - b.score || a.index - b.index)
		.map((entry) => entry.target);
}
