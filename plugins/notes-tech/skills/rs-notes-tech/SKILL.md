---
name: rs-notes-tech
description: Turn a programming article into a technical note with the context, the main conclusion and the reasoning behind it. Use when the user shares a link to an article, post or talk about programming and asks to note, save or summarize it.
---

# Technical note

If the project has `.agents/overrides/rs-notes-tech.md`, read it first. Where it conflicts with this skill, it wins. It names the folders and the note language.

Draft. The format may change.

## Steps

1. **Fetch.** Read the whole article yourself. Never ask the user to paste it.
2. **Place.** Find the folder whose notes cover the topic. When the vault already has a note on the same question, ask whether to extend it or write a new one.
3. **Note.** Write `<folder>/<question or topic>.md` in the format below. Keep the article's claims, numbers and names. Leave out intros, ads and repetition.
4. **Check.** Mark claims that depend on a date, such as prices, versions or free tiers, with the year of the article.
5. **Review.** Check the article's claims against primary sources: official docs, specs, release notes, source code. In chat, never in the note, give:
   - **Verdict:** whether you agree, in one or two sentences.
   - **Proposals:** numbered corrections, missing caveats and disagreements. Each says what to change in the note and cites the sources behind it as links. Mark a proposal that rests on your own reasoning without a source as such.
6. **Apply.** The user accepts or rejects proposals by number. Work the accepted ones into the note, with their sources under `**Sources:**` at the end. Leave rejected ones out.
7. **Links.** Run the `rs-notes-links` skill on the new note.
8. **Report.** Name the note. Commit only when asked.

## Note format

```markdown
Source: [<title>](<url>), <author>, <year>

**Context:** <the question the article answers>

**Main conclusion:** <one or two sentences>

**Reasoning:**

- **<point>:** <why>

**When not:** <where the conclusion does not hold, when the article says>

**Sources:** <only after accepted proposals>
- [<title>](<url>)
```

Use a table to compare more than two options.
