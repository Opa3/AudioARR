/**
 * The notes of a release (Markdown, written by hand on GitHub) as a small tree the page draws
 * with its own elements. Nothing is turned into HTML: a heading, a list or a link in the notes
 * can never bring script or markup with it, and a link only counts if it leads to http or https.
 *
 * Only what the notes use is understood: headings (`#` to `###`), paragraphs, lists with `-` or
 * `*` or `1.`, `**bold**`, `*italic*`, `` `code` `` and `[text](https://…)`. Everything else
 * stays as it was written.
 */

export type Inline =
	| { kind: 'text'; text: string }
	| { kind: 'bold'; children: Inline[] }
	| { kind: 'italic'; children: Inline[] }
	| { kind: 'code'; text: string }
	| { kind: 'link'; href: string; children: Inline[] };

export type Block =
	| { kind: 'heading'; level: 1 | 2 | 3; children: Inline[] }
	| { kind: 'paragraph'; children: Inline[] }
	| { kind: 'list'; ordered: boolean; items: Inline[][] };

/** A link the page may follow: an absolute address with http or https, nothing else. */
export function safeHref(href: string): string | null {
	try {
		const url = new URL(href.trim());
		return url.protocol === 'https:' || url.protocol === 'http:' ? url.href : null;
	} catch {
		return null;
	}
}

const LINK = /^\[([^\]\n]+)\]\(([^()\s]+)\)/;

/** The text of one line, with bold, italic, code and links. */
export function inline(text: string): Inline[] {
	const out: Inline[] = [];
	let plain = '';
	const flush = () => {
		if (plain) out.push({ kind: 'text', text: plain });
		plain = '';
	};
	let i = 0;
	while (i < text.length) {
		const rest = text.slice(i);
		if (rest.startsWith('`')) {
			const end = rest.indexOf('`', 1);
			if (end > 1) {
				flush();
				out.push({ kind: 'code', text: rest.slice(1, end) });
				i += end + 1;
				continue;
			}
		}
		if (rest.startsWith('**')) {
			const end = rest.indexOf('**', 2);
			if (end > 2) {
				flush();
				out.push({ kind: 'bold', children: inline(rest.slice(2, end)) });
				i += end + 2;
				continue;
			}
		}
		if (rest.startsWith('*') && !rest.startsWith('**')) {
			const end = rest.indexOf('*', 1);
			if (end > 1 && !/\s/.test(rest[1] ?? '') && !/\s/.test(rest[end - 1] ?? '')) {
				flush();
				out.push({ kind: 'italic', children: inline(rest.slice(1, end)) });
				i += end + 1;
				continue;
			}
		}
		if (rest.startsWith('[')) {
			const found = LINK.exec(rest);
			const href = found ? safeHref(found[2] ?? '') : null;
			if (found && href) {
				flush();
				out.push({ kind: 'link', href, children: inline(found[1] ?? '') });
				i += found[0].length;
				continue;
			}
		}
		plain += text[i];
		i += 1;
	}
	flush();
	return out;
}

const HEADING = /^(#{1,3})\s+(.+?)\s*#*$/;
const BULLET = /^\s*[-*]\s+(.*)$/;
const NUMBERED = /^\s*\d+[.)]\s+(.*)$/;

/** The notes as blocks. Empty notes give no blocks. */
export function releaseNotes(markdown: string): Block[] {
	const blocks: Block[] = [];
	let paragraph: string[] = [];
	let list: { ordered: boolean; items: string[] } | null = null;

	const endParagraph = () => {
		if (paragraph.length) blocks.push({ kind: 'paragraph', children: inline(paragraph.join(' ')) });
		paragraph = [];
	};
	const endList = () => {
		if (list) {
			blocks.push({ kind: 'list', ordered: list.ordered, items: list.items.map(inline) });
		}
		list = null;
	};

	for (const line of markdown.replace(/\r\n?/g, '\n').split('\n')) {
		const heading = HEADING.exec(line);
		const bullet = BULLET.exec(line);
		const numbered = bullet ? null : NUMBERED.exec(line);
		if (!line.trim()) {
			endParagraph();
			endList();
		} else if (heading) {
			endParagraph();
			endList();
			blocks.push({
				kind: 'heading',
				level: (heading[1]?.length ?? 1) as 1 | 2 | 3,
				children: inline(heading[2] ?? '')
			});
		} else if (bullet || numbered) {
			endParagraph();
			const ordered = numbered !== null;
			if (list && list.ordered !== ordered) endList();
			list ??= { ordered, items: [] };
			list.items.push((bullet ?? numbered)?.[1] ?? '');
		} else if (list && /^\s+\S/.test(line)) {
			// A wrapped line of the last list item.
			list.items[list.items.length - 1] += ` ${line.trim()}`;
		} else {
			endList();
			paragraph.push(line.trim());
		}
	}
	endParagraph();
	endList();
	return blocks;
}
