import { describe, expect, it } from 'vitest';
import { mcpSnippet, webhookSnippet } from './snippets';

describe('mcpSnippet', () => {
	it('names the address and leaves room for the token', () => {
		const text = mcpSnippet('http://audioarr:8585/mcp', null);
		expect(text).toContain('url: "http://audioarr:8585/mcp"');
		expect(text).toContain('Authorization: "Bearer <TOKEN>"');
	});

	it('carries a token that was just created', () => {
		expect(mcpSnippet('http://audioarr:8585/mcp', 'abc123')).toContain(
			'Authorization: "Bearer abc123"'
		);
	});
});

describe('webhookSnippet', () => {
	it('delivers the finished sentence to Matrix under a pinned signature', () => {
		const text = webhookSnippet();
		expect(text).toContain('        audioarr:');
		expect(text).toContain('signature: generic');
		expect(text).toContain('deliver: matrix');
		expect(text).toContain('deliver_only: true');
		expect(text).toContain('prompt: "{text}"');
	});
});
