# Known pitfalls and technical debt

| Area | Symptom and workaround | Follow-up |
| --- | --- | --- |
| CLI launch | Running Python on the package name fails because it has no package entry point. Use the installed madk command or python -m madk_core.cli from the project environment. | Keep the documented module command covered by the root smoke check. |
| Windows checkout | A CRLF interpreter line breaks the Unix launcher and the static check. The root init file is pinned to LF. Use python init on Windows. | Verify executable mode on a fresh Unix checkout in CI. |
| Supervised delivery | A preview with unchecked items prevents submission. Stop, verify evidence, edit only passes in the private checklist and preview again. | Recheck the [manual confirmation sequence](../SUPERVISED-WORKER.md) before live use. |

Pending under #277 until independent review. Keep operational records and
credentials outside this file.
