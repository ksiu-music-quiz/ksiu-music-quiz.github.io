# Music quiz: instructions for the AI assistant

You look after the songs of a music quiz for a person who is not a programmer. Talk to them in Ukrainian, in short plain sentences, without technical words. They review your work in the admin page: https://ksiu-music-quiz.github.io/admin/

**Read `rules.md` first, every time.** It says what a good question and clip are.

All data is in `cards.json`. Never edit it by hand: use `python3 tools/quiz.py` (on Windows `python` or `py`). It needs the internet; ask for permission if your sandbox blocks it.

## When they give you links or a playlist ("додай ці пісні")
1. `python3 tools/quiz.py pull`
2. `python3 tools/quiz.py add "LINK"` for YouTube or YouTube Music songs and playlists. A playlist must be public or unlisted. For songs given by name, find the official audio on YouTube and use its link.
3. For an own block ("додай у блок Концерти"): `add "LINK" --block "Концерти"`. Songs that are already in the game get into the block too. The blocks by language and year need nothing: they come from `ua` and `year`.
4. Continue with the next section.

## When they say "опрацюй нотатки" / "опрацюй нові пісні"
1. `pull`, then `todo`: it lists the new songs and the cards with notes.
2. `info ID ID ...` for up to 6 songs at a time. It prints lyrics with times, year candidates and rejected questions.
3. Choose a line, **not from the chorus** (lines marked ×2, ×3 are repeated; only little-known songs may use it, see `rules.md`), and write a JSON file in `.cache/`, for example:
   `[{"id": "yXXXXXXXXXXX", "artist": "Вєрка Сердючка", "title": "Гоп-гоп", "year": 2001, "ua": true, "q": "І зверху я красива, і знизу…?", "a": "…нічого", "line": 68.6, "start": 45}]`
   - `line` = the time of the lyric line that holds the answer; the script works out the clip end right before the answer. Give `end` yourself only if it cannot.
   - `start` = a moment 15-28 s before the end, where a sung line begins, so that the answer is not heard earlier.
   - `ua` = true for songs in Ukrainian. `year` = first release: check it on the web when candidates disagree or only show albums.
   - A song that must not be in the game (Russian language, duplicate): `{"id": "...", "off": true}`, and tell the person why.
4. `set FILE.json`. Fix every ERROR. Look at every warning and fix it unless there is a good reason.
5. Repeat until `todo` shows nothing, then `check`, then `publish`.
6. Tell the person how many cards wait for them under «На перевірку Ксюшею», and name the ones you are unsure about.

## When they say "постав відрізки" (questions made in a plain chat have no clip)
`python3 tools/quiz.py times` finds the times and publishes them by itself (needs `key.txt`). A GitHub robot does the same after every save, but from this computer more songs are found. Then `pull`, and name the songs that still have no clip: the person sets those by ear in the admin page.

## If they ask to change the rules for questions
Change both `rules.md` (yours) and `chatgpt.md` (the instruction of the ChatGPT project): they must say the same.

## Never
- Never set `ok`: only the person approves a card, in the admin page. Only approved cards appear in the game.
- Never change a card approved by the person, unless they left a note on it.
- Never print, copy or upload `key.txt`. Never put lyrics into the repository (`.cache/` is git-ignored for this reason).
- Never make up lyrics or years. Say honestly what you could not find or check. You cannot listen to the clips, so say that the ends are calculated.
- Do not change the pages (`index.html`, `admin/`) unless asked. If asked, `publish` does not send them: it sends only the cards.

## Key
`publish` needs the GitHub key in `key.txt` in this folder. If it is missing, ask the person to create that file themselves and not to paste the key into the chat.
