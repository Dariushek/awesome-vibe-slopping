---
name: rs-notes-links
description: Find existing notes related to a new note, propose links for the user to accept, then add the accepted ones. Use after adding any new note to a notes vault, whatever the topic, or when the user asks to link a note to related ones.
---

# Note links

If the project has `.agents/overrides/rs-notes-links.md`, read it first. Where it conflicts with this skill, it wins.

## Steps

1. **Search.** Take the new note's topic, key terms, names, tools and ingredients. Search the whole vault for them by file name and content, not only the note's own folder. Skip archives, attachments and the note itself.
2. **Read.** Open each candidate and confirm the relation. A shared word is not a relation.
3. **Propose.** In chat, list the candidates numbered, strongest first. For each give the note path and one line on why it relates, such as same question, prerequisite, alternative, uses this or part of. At most ten. When nothing relates, say so and stop.
4. **Apply.** The user accepts by number. Add the accepted links to the new note as `[[note name]]`:
   - inline, where the note already names the linked topic;
   - otherwise in a related section at the end, before trailing embeds such as a photo. The heading follows the note language: `**Related:**`, `**Powiązane:**`.
5. **Backlinks.** Never edit the linked notes unless the user asks.
6. **Report.** Name the links added. Commit only when asked.
