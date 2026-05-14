# Optional Skills

Optional skills are official Hermes skills that are heavier, niche, or
dependency-sensitive enough to stay out of the default skill set.

Each optional skill lives at:

```text
optional-skills/<category>/<skill>/SKILL.md
```

Install them explicitly with the skills hub flow:

```bash
hermes skills install official/<category>/<skill>
```

Use this tree when a workflow requires large dependencies, uncommon external
services, specialized domains, or platform assumptions that should not affect
the default Hermes install.

For common lightweight workflows, prefer `skills/`.

