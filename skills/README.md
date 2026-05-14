# Bundled Skills

Bundled skills are shipped with Hermes Agent and are loadable by default. Each
skill lives at:

```text
skills/<category>/<skill>/SKILL.md
```

Use bundled skills for broadly useful, lightweight workflows that should ship
with the base repository. Heavier or niche workflows belong in
`optional-skills/`.

## Placement

- Put software engineering workflows in `skills/software-development/`.
- Put agent and coding-agent workflows in `skills/autonomous-ai-agents/`.
- Put platform-specific productivity integrations in `skills/productivity/`,
  `skills/github/`, `skills/email/`, or the closest existing category.
- Keep helpers in `scripts/`, references in `references/`, and templates in
  `templates/` under the skill directory.

## Authoring

Follow the skill authoring standards in `AGENTS.md` and
`website/docs/developer-guide/creating-skills.md`. New skills should keep
frontmatter descriptions short, declare supported platforms, and include
focused tests when helper scripts or parsing logic are added.

