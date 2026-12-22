/**
 * "**Danke!** {thanks}" after an answer to a question (prototype-spec §7.4): the bold lead, then
 * the thanks of the answer (`questions.<reason>.thanksYes` / `thanksNo`). A thanks that already
 * starts with the word ("Danke, deine Antwort ist beim Admin.") goes without the lead, so that
 * nobody reads "Danke! Danke, …".
 */
export function thankYou(thanks: string, lead: string): { lead: string | null; text: string } {
	const word = (text: string): string => /^\p{L}+/u.exec(text.trim())?.[0].toLowerCase() ?? '';
	const start = word(lead);
	const doubled = start !== '' && word(thanks).startsWith(start);
	return { lead: doubled ? null : lead, text: thanks };
}
