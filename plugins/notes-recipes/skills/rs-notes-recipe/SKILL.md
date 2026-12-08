---
name: rs-notes-recipe
description: Turn a recipe link into a note with a dish photo. Use when the user shares a link to a recipe, such as an Instagram or TikTok reel, a Facebook post or a recipe site, and asks to add, save or extract it.
---

# Recipe note

If the project has `.agents/overrides/rs-notes-recipe.md`, read it first. Where it conflicts with this skill, it wins. It names the folders and the note language.

## Folders

- **Review folder:** every new recipe goes here, never straight into a category folder. The user files it after checking it. A category may have its own review folder, such as one for bread.
- **Files folder:** dish photos.

Without an override, ask for both once.

## Steps

1. **Fetch.** Get the recipe yourself. Never ask the user to paste it.
   - Instagram, TikTok, Facebook reels: `yt-dlp --skip-download --write-description --write-info-json --write-thumbnail --convert-thumbnails jpg -o <name> <url>`. The recipe is usually in the `.description` file.
   - Facebook text or photo posts: yt-dlp fails. Render the post with the `playwright` skill, read `[data-ad-preview="message"]` and `og:image`.
   - Recipe sites: fetch the page, read ingredients, steps, yield and `og:image`.
   - Work with downloads in a scratch directory, never in the vault.
2. **Photo.** Look at the image before using it. It must show the finished dish. A thumbnail with a text overlay is no good: take a clean frame from the video with `ffmpeg`. Save it as `<files folder>/<recipe name>.jpg`.
3. **Note.** Write `<review folder>/<recipe name>.md` in the format below, in the note language. Compress steps to short imperative sentences. Keep every quantity.
4. **Link.** When the recipe is a part of another note, such as a sauce or a starter, replace that part with a `[[<recipe name>]]` link and say what you removed.
5. **Links.** Run the `rs-notes-links` skill on the new note.
6. **Report.** Name the note and the photo. Commit only when asked.

## Note format

```markdown
Źródło: [<author or site>](<url>)
Porcje: <yield>
Czas: <time, when given>
## Składniki
### <group, only when the recipe has groups>
- <quantity> <ingredient>
## Przygotowanie
1. <step>
## Wskazówki
- <tip, only when the source has useful ones>

![[<recipe name>.jpg]]
```

The headings follow the note language. Follow the vault's existing notes where they differ.
