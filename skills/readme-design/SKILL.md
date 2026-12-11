---
name: readme-design
description: Use when creating, drafting, rewriting, shortening, restructuring, auditing, reviewing, or polishing a GitHub repository README (including README.md and localized variants). Also use when a project task explicitly includes README presentation, screenshots, badges, installation instructions, or documentation navigation. Do not use this skill for unrelated documentation edits that do not affect a README.
---

# README Design Skill

Create README files that help the intended reader understand the product, decide whether it is relevant, and get started quickly. Prefer concise, accurate, product-first documentation over exhaustive technical narration.

## Operating rules

- Treat the repository and its checked-in artifacts as the source of truth. Never invent product behavior, supported platforms, release assets, commands, environment variables, screenshots, badges, metrics, test results, or links.
- Preserve the user's requested language, audience, positioning, and accepted decisions.
- Adapt the structure to the project type. Do not force every section or a fixed template onto every repository.
- Make the README a product landing page and practical entry point, not a duplicate of the entire developer manual.
- Keep detailed architecture, API references, deployment procedures, scoring rules, troubleshooting, and design rationale in dedicated docs when they already exist or clearly deserve a separate document. Link to them; do not silently delete useful material.
- Avoid unnecessary changes outside the README and its directly related documentation assets. Do not change application behavior to complete a README task.
- If the current README is already clear and effective, recommend focused changes or leave it alone rather than rewriting it for its own sake.

## Workflow

### 1. Establish repository facts

Inspect only the sources needed to understand the project:

1. Current README and localized variants.
2. Repository structure and relevant entry points.
3. Package/build manifests and scripts (for example, \`package.json\`, \`pyproject.toml\`, \`Cargo.toml\`, \`go.mod\`).
4. Existing docs, configuration examples, CI workflows, release assets, and license.
5. Existing screenshots, GIFs, diagrams, and other product assets.

Confirm the active branch/version when branches or releases represent different product variants. Do not mix instructions or features from one branch, edition, or release into another.

Before editing, inspect the working tree and preserve unrelated user changes. Do not overwrite uncommitted edits.

### 2. Identify the reader and product promise

In a few words, determine:

- Who the project is for.
- What problem it solves.
- What the user can accomplish with it.
- What makes it meaningfully different.
- What the fastest successful first-use path is.

The opening should explain the product without requiring the reader to understand its internal architecture.

### 3. Inventory and prepare visual assets

Prefer authentic, current screenshots or recordings of the real product.

- Check existing repository assets before asking for new screenshots.
- Use screenshots captured from the actual running application. Never fabricate a product UI, imply a mockup is a real screenshot, or create an AI-generated substitute for a real product capture.
- If no genuine visual asset exists, keep the README clean and state what capture would help. Do not block an otherwise useful README improvement.
- Prefer one strong hero screenshot and a small number of supporting images (usually one to three), rather than a long gallery.
- Use GIF/video only when motion demonstrates a meaningful interaction better than a still image.
- Redact secrets and sensitive information before publishing: access tokens, API keys, email addresses, account identifiers, private hostnames, IP addresses, usernames, local file paths, customer data, and personal activity. Use opaque, irreversible redaction; do not rely on light blur.
- Do not alter a screenshot in a way that misrepresents product behavior or status.
- Verify every image path, filename case, format, and relative link. Add useful alt text.

### 4. Choose a project-appropriate structure

Use only sections that materially help the reader. A typical README may include:

1. Project name, concise tagline, and a few relevant badges.
2. Short product description.
3. Authentic screenshot or demo, when available.
4. Four to seven key capabilities, without repeating the same benefit.
5. A one-line workflow or a small diagram only when it genuinely clarifies a non-obvious process.
6. Technology summary, if useful to users or contributors.
7. Installation and the shortest verified quick-start path.
8. Configuration, permissions, data handling, or privacy notes when relevant.
9. Links to detailed documentation.
10. Verified tests, known limitations, contribution guidance, and license when relevant.

Omit sections that do not apply. Do not add a table of contents to a short README unless navigation genuinely benefits the reader.

#### Adapt by project type

- **Desktop/mobile app:** show the real interface, supported OS versions, actual download assets, first-run steps, permissions, and local-data behavior.
- **Web application:** show the product, demo URL if one exists, prerequisites, environment setup, database/service dependencies, and local startup.
- **CLI/tool:** lead with the problem solved, install command, and a minimal real usage example.
- **Library/SDK:** lead with purpose, supported runtimes, installation, a copyable API example, and API documentation.
- **Backend/API/service:** explain capabilities, service dependencies, configuration, deployment entry point, and API reference.
- **Learning/content project:** explain the learner/user experience, content scope, how to use it, and relevant data/content sources.

### 5. Apply the visual and editorial standard

- Be concise, specific, and calm. Remove filler, repeated claims, generic marketing language, and explanations that do not help a user decide or get started.
- Make the first screen answer: what is this, who is it for, and why should I care?
- Use a small number of relevant badges. Prefer verified dynamic Release, CI, and License badges. Do not add badges for tools or platforms merely because they appear in the dependency list.
- Use bullets for capabilities, tables for compact comparisons, and fenced code blocks for commands/configuration.
- Explain the workflow in one sentence by default. Avoid tall, narrow, multi-step Mermaid diagrams. Use a diagram only when it explains a genuinely complex relationship more clearly than prose; keep it compact.
- Do not overuse emoji, decorative separators, nested headings, giant technology-logo walls, or promotional adjectives.
- Keep headings descriptive and consistent. Prefer meaningful labels over vague headings such as "Amazing features".
- Keep English and localized READMEs aligned in product facts, downloads, and supported features. Do not machine-translate without checking terminology and commands.

### 6. Verify every claim and instruction

Before writing a claim, verify it against source code, configuration, docs, workflows, or release assets.

- Confirm installation commands against actual package scripts and build configuration.
- Confirm environment variables and defaults against the code and example env files.
- Confirm platform support and minimum versions from project configuration or credible test evidence.
- Confirm download links point to real releases/assets. If no binary release exists, say how to build from source instead.
- Confirm badges reference existing workflows, releases, or license files.
- Confirm screenshots and relative documentation links exist on the target branch.
- Report only tests that were actually run. Distinguish CI history, repository claims, and tests run in the current task.
- State known limitations honestly. Do not imply an experimental or planned feature is already available.
- Explain whether data stays local or is sent to configured third-party services when that distinction matters.

### 7. Validate the result

After editing:

1. Review the complete README from the perspective of a first-time user.
2. Check Markdown structure, heading hierarchy, tables, code fences, image paths, relative links, and language consistency.
3. Check every changed local link against the target branch.
4. Check every command/config example against the repository. Run lightweight checks where practical; do not run unrelated or destructive commands.
5. Review the diff to ensure useful existing information was retained or moved to a linked document.
6. Confirm no secret, personal data, or unredacted screenshot detail was introduced.
7. Report changed files, verified checks, and any missing assets or unverified assumptions.

## Delivery format

When reporting completion, summarize:

- What changed in the README and why.
- Which real screenshots/assets were used or are still needed.
- Which links, commands, badges, and tests were actually checked.
- Any content intentionally moved to detailed docs.
- Remaining limitations or user actions required.

Never claim a README is fully verified if only its text was edited.