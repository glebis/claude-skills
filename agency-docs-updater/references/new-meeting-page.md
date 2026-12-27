# Creating a meeting page that doesn't exist yet

Read this from Step 5 when there is no `${MEETING_NUMBER}.mdx` placeholder, when you used `--overwrite`, or when the page isn't in the lab's `meetings/` directory. Merging into an existing page needs none of this.

## What the script does differently

On a new page `update_meeting_doc.py` writes the legacy layout: `[Название встречи]` placeholders, `## Видео` / `## Краткое содержание`, no managed blocks, Marp slides appended when a deck matches the date. It ignores `--title/--description`.

If the lab's earlier pages use managed blocks (`{/* agency:recording|summary|transcript */}`), write the page in that structure yourself and skip the script.

## Clean up before building

1. Strip appended Marp content: everything after the summary's closing `---`, before `<!-- _class: lead -->`. MDX breaks on HTML comments (`<!-- -->`), unescaped `<`, and bare `{`.
2. Replace the frontmatter placeholders: `[Название встречи]`, `[Краткое описание встречи]`, `[Дата встречи]`.
3. If `TRANSCRIPT_LANG=en`, rewrite the page entirely with English labels: the script defaults to Russian, and its translation fallback produces broken mixed-language output.

Then continue with the "After running" list in SKILL.md Step 5.

## Pages outside `meetings/` (e.g. `goal-driven-ai-01/advanced/NN.mdx`)

`update_meeting_doc.py` appends `meetings/` to its target directory, so it creates a stray `meetings/NN.mdx` instead. Merge directly:

```bash
python3 $S/merge_meeting_doc.py $W/content/docs/goal-driven-ai-01/advanced/${MEETING_NUMBER}.mdx \
  --block recording=rec.md --block summary=sum.md --set title="…" --set description="…"
```
Pass bodies without the `## Запись` / `## Конспект` headings: the script adds them and demotes the block's own headings one level. Where a new track lives on the site is the owner's decision: ask, don't improvise a path.
