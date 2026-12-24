/**
 * What goes into `~/.hermes/config.yaml` so Hermes Agent talks to AudioARR (docs/hermes.md).
 * Kept apart from the component so the texts can be tested.
 */

/** The name of AudioARR's entry in the agent's configuration (docs/hermes.md). */
export const SERVER_NAME = 'audioarr';

/** A tool as Hermes names it: `mcp_<server>_<tool>`. */
export function toolName(tool: string): string {
	return `mcp_${SERVER_NAME}_${tool}`;
}

export const TOKEN_PLACEHOLDER = '<TOKEN>';
export const SECRET_PLACEHOLDER = '<SECRET>';

/** AudioARR as an MCP server of the agent. `token` is only known right after it was created. */
export function mcpSnippet(address: string, token: string | null): string {
	return [
		'mcp_servers:',
		`  ${SERVER_NAME}:`,
		`    url: "${address}"`,
		'    headers:',
		`      Authorization: "Bearer ${token ?? TOKEN_PLACEHOLDER}"`
	].join('\n');
}

/**
 * The webhook route AudioARR reports to. `deliver_only` passes the finished sentence on without
 * the language model; `mirror_to_session` lets the agent know what a reply refers to.
 */
export function webhookSnippet(route = SERVER_NAME): string {
	return [
		'platforms:',
		'  webhook:',
		'    enabled: true',
		'    extra:',
		'      port: 8644',
		'      routes:',
		`        ${route}:`,
		`          secret: "${SECRET_PLACEHOLDER}"`,
		'          signature: generic',
		'          deliver: matrix',
		'          deliver_only: true',
		'          mirror_to_session: true',
		'          prompt: "{text}"'
	].join('\n');
}
