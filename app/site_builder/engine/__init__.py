"""The chat-first site engine: turns a request and a business brief into a bundle (build) or a patch
(edit), checks it, and saves it as a version. See docs/sop/site-bundle-engine.md.

Entry points: `build_brief`, `plan_direction`, `build_bundle`, `edit_bundle`, `update_project_brief`
and, for a worker, `run_generate` / `run_edit` (runner.py). Import the submodules directly; this
package keeps its namespace empty so that importing the parsers and prompts does not pull in the
database layer.
"""
