---
name: rs-notes-place
description: Add a place to visit from a link to the note of its category, with its name, a short description, a map link and its website. Use when the user shares a link to a place, such as a restaurant, an attraction or a stay, from an Instagram or TikTok reel, a post, a map or a website, and asks to save it or calls it a place to visit.
---

# Place to visit

If the project has `.agents/overrides/rs-notes-place.md`, read it first. Where it conflicts with this skill, it wins. It lists the categories and the note of each.

## Category

The user names the category, and it picks the note. Match loosely: a synonym or an inflected form names the same category. When no category is named, or none matches, ask with the list of categories. Never guess from the place itself. Without an override, ask for the note path.

## Steps

1. **Fetch.** Read the link yourself. Never ask the user to paste it.
   - Instagram, TikTok, Facebook reels: `yt-dlp --skip-download --write-description --write-info-json -o <name> <url>`. The place is usually in the `.description` file, after a pin emoji or a tagged account.
   - Posts yt-dlp cannot read and other pages: render them with the `playwright` skill.
   - Work with downloads in a scratch directory, never in the vault.
2. **Identify.** Find the place's name, city, address and what it is: cuisine or kind of place, what it is known for, prices or tips the source gives. When the source names more than one place, or none clearly, ask.
3. **Look up.** Search the web for the name and address:
   - **Map link:** the place's Google Maps link. Without one, use `https://www.google.com/maps/search/?api=1&query=<name, address, city>`, URL-encoded.
   - **Website:** the place's own site. Without one, its own social profile, such as the account tagged in the reel. Skip it when there is neither.
4. **Duplicates.** Search the vault for the name. When the place is already there, say where and stop.
5. **Description.** One short sentence in the note language: what the place is and why it is worth a visit. Facts from the source and the lookup only, no praise.
6. **Note.** Append the entry to the category note in the format below. Follow the note's existing entries where they differ, such as the heading level. When the note groups entries into sections, such as city districts, put the entry at the end of the section the address falls in. When none fits, ask.
7. **Report.** Name the note and the entry, and say what you could not find. Commit only when asked.

## Entry format

```markdown

### [<name>](<map link>)
<description>
<website>
```
