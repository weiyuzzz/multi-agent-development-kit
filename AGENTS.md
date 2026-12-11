# Repository Instructions for AI Coding Agents

This repository implements the Multi-Agent Development Kit itself. Before making changes:

1. Read \`README.md\`, \`docs/CORE-PROTOCOL.md\`, and the relevant Leader/Worker Skill.
2. Preserve the user's accepted Brainstorm decisions recorded in the protocol and ADRs.
3. Keep the core package platform-neutral; platform-specific integrations belong in adapters.
4. Add tests for state transitions, concurrency rules, and recovery behavior.
5. Update JSON Schemas and documentation whenever persisted data changes.
6. Do not claim GitHub integration, Web functionality, quota reading, or session wake-up is implemented unless working code and tests exist.
7. Never add credentials, tokens, cookies, or secrets to source files, examples, or Git history.
8. Run \`python -m pytest -q\` and \`python -m compileall -q src tests\` before delivery.
9. Use one branch per Issue and provide a pushed checkpoint Commit before any handoff.
10. When creating, rewriting, reviewing, or polishing a README in this repository, read and follow \`skills/readme-design/SKILL.md\`. For other repositories, use the installed \`readme-design\` Skill when available.

The project follows: **GitHub stores facts; the Leader decides; Workers execute.**
