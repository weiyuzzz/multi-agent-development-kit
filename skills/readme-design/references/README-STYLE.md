# README Style Reference

This reference records the user's preferred README direction. It is guidance, not a mandatory visual template.

## Overall direction

**Concise, product-first, visually grounded, technically trustworthy.**

The README should feel like the front page of a polished open-source project: the reader understands the product quickly, sees the real experience when visual assets exist, and can find installation or deeper documentation without scrolling through a technical essay.

The desired style is inspired by the information hierarchy and restraint of:

- [Magpie](https://github.com/yetone/magpie)
- [OpenAI Codex](https://github.com/openai/codex)
- [Claude Code](https://github.com/anthropics/claude-code)
- [OrchardScreen](https://github.com/shenxianovo/OrchardScreen)

Borrow the principles; do not copy another project's wording, assets, branding, or exact layout.

## Preferred hierarchy

A useful default order is:

1. Centered or otherwise clearly presented project identity.
2. One-sentence product promise.
3. A small set of verified badges.
4. Language switch or primary download/demo link when applicable.
5. One authentic hero screenshot or a compact image group.
6. Key features.
7. A concise quick-start section.
8. Configuration/privacy notes that affect first use.
9. Links to detailed documentation.

The order should change when a project type needs a different first action (for example, a CLI should show its install/use command early).

## Editorial preferences

- Prefer a short explanation over a long process diagram.
- A workflow usually fits in one line, for example: \`Select → Shortcut → Capture → Save\`.
- Do not include a tall Mermaid flowchart merely to restate a simple sequence.
- Do not repeat the same feature in the introduction, feature list, workflow, and usage section.
- Keep the main README focused; put implementation details in \`docs/\`.
- Avoid large badge collections, oversized tables, unnecessary TOCs, and generic AI-sounding prose.
- Do not delete useful information just to reach an arbitrary character count. Move it to a relevant document and link it.

## Visual assets

- Real product screenshots are more persuasive than decorative diagrams.
- For desktop apps, a hero screenshot can be followed by one or two screenshots of the most important workflows.
- For web products, show the actual primary screen and, where useful, one result/report screen.
- Use GIFs for interactions that cannot be understood from a still image.
- Redact private device names, account names, timestamps, file paths, addresses, tokens, and customer data before committing screenshots.
- Never invent or AI-generate an image that is presented as a real product screenshot.
- If screenshots are not available, leave a clear placeholder plan in the delivery report; do not add broken image references.

## Examples from the user's projects

These examples are references for editorial decisions, not templates to copy blindly:

- [MacWinSync](https://github.com/weiyuzzz/MacWinSync): product identity, compact badges, bilingual navigation, and genuine application screenshots.
- [Word Collector](https://github.com/weiyuzzz/word-collector): a one-line workflow is preferable to a tall Mermaid diagram when the process is simple.
- [IELTS Test](https://github.com/weiyuzzz/ielts-test): lead with the real product capabilities, keep local setup and service configuration actionable, and link detailed technical material rather than reproducing it all on the front page.

## Badge policy

Use only badges that help a visitor assess project status or compatibility. Typical candidates:

- Release/version, only when a real release workflow/tag exists.
- CI status, only when the referenced workflow exists.
- License, only when the repository contains the corresponding license.
- Platform/runtime, only when supported by configuration or credible test evidence.

Do not use static badges that can become misleading. Do not present a passing badge as proof that all features work on every platform.

## Screenshot redaction checklist

Before committing a screenshot, inspect it at full resolution and redact, when present:

- Personal names and account/device identifiers.
- Email addresses, tokens, API keys, session IDs, and other credentials.
- Public or private IP addresses and private hostnames.
- Local paths that reveal a person's identity or private folder structure.
- Customer/user records, messages, notifications, and private activity.
- Timestamps or location information when they are not needed to demonstrate the feature.

Use solid opaque masks or crop the sensitive area. Verify the final exported image, not only the editor preview.