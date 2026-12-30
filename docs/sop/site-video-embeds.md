# SOP: video on chat-built sites

**Date:** 2026-12-30 · **Branch:** `feature/site-video` → `develop` · **Companions:** luran-sites#37 (page policy, deploy by hand) · luran-dashboard#195 (preview frame, into `staging`) · No migration, no endpoint or API shape change (so no FE guide change)

## What shipped
| The owner pastes in chat | Visitors get |
|---|---|
| a YouTube link (watch, `youtu.be`, shorts, live, embed) | the video plays on the page |
| a Vimeo link (plain, unlisted with its hash, player, channel, group) | the video plays on the page |
| any other web link, a playlist included | a "Watch video" button that opens it; nothing is embedded |

**Not built, by the owner's decision (2026-12-30):** video uploads by users (ruled out), direct `.mp4` playback (an `.mp4` link becomes a button), background video.

**Parked for later, not dropped:** AI-generated video loops with plan credits. They need somewhere to store and serve the files, and there is no budget for that now.

## Why
Owners want their videos on their sites. The builder could not do it: the model was told never to write `<iframe>`, nothing turned a watch link into a player address, and Vimeo was not allowed.

## How
The model never writes a player. It writes a marker with the owner's link, exactly as typed:

```html
<div class="video" data-luran-video="https://youtu.be/VIDEO_ID_11" title="what it shows"></div>
```

`expand_videos` (`app/site_builder/bundle/video.py`) puts the player or button inside it, at the one place where the model's answer is split into blocks (`engine/directives.py`), so the live progress, the first build, edits and the scan all read the finished markup.

| Point | Decision |
|---|---|
| Who builds the address | Code, from a validated id (YouTube: 11 characters, not the words `videoseries` or `live_stream`; Vimeo: digits, optional hex hash). Nothing else from the link reaches a player |
| Hosts | Matched exactly: `youtube.com.evil.test` is just "another link", so a button |
| The gate | Still the safety scan. `is_frame_allowed` (`bundle/urls.py`) takes `www.youtube-nocookie.com/embed/<id>`, `player.vimeo.com/video/<digits>` and Google Maps only. No query is allowed but Vimeo's `h=<hex>`: a query such as `list=` turns a player to other videos |
| A video the owner never gave | Refused as an ungrounded claim of kind `video` (`engine/grounding.py`). Every marker and every frame but a map is claimed unless it matches a **whole link** parsed from the owner's words (same video however it is spelled). The first of a doubled attribute counts, as in a browser, and comments are removed first |
| Full screen | The player may; a page script may not (`requestFullscreen` and vendor spellings are `js-forbidden`). The preview frame's `allow` would otherwise let a generated page imitate a sign-in screen |
| Speed | `expand_videos` runs before the size and nesting limits, so its time grows in line with the page: 40 KB of unclosed tags took about 6 s, now under 0.1 s. Markup over twice the section limit is left untouched |
| Player | Responsive 16:9 (shorts 9:16, max 360 px), `title` for screen readers ("Video" when none), lazy loaded, full screen allowed |
| Referrer | `referrerpolicy="strict-origin-when-cross-origin"` on the player. The preview page sends none, and YouTube then shows "Error 153" |
| Button words | "Watch video", or the marker's `data-label` for a site in another language |
| Editing | The marker is kept in the stored page, so changing its link changes the player; a second pass changes nothing |
| Model habit | An `<iframe>` with a YouTube or Vimeo link that the model writes anyway is converted the same way |
| Rejected | A new `<luran-video>` part drawn by the renderer: it needs a renderer release for every change, and the scan and preview would need it too |

Prompt: a "Video" section in `engine/prompts/design_guide.md`, plus one line in the edit rules.

## Fixed after review (2026-12-30)
An independent review and the automated commit review ran before the merge. Each fix had a failing test first.

| Found | Fix |
|---|---|
| The video ownership check could be walked around: a doubled `src`, a playlist query, `<!-->`, a Vimeo id inside the owner's phone number | As in the table above |
| A generated page could go full screen by script | `js-forbidden` |
| Expanding markers was quadratic | Linear |
| **Older:** the safety scan could be blinded. A `<!--` inside an attribute or `<! ...>`, a comment after a lone `<`, or a `<textarea>`, `<title>` or `<iframe>` holding `<` hid the real elements after it (a password box, a script or an outside frame could pass; the page's security policy still blocked scripts and outside frames) | `strip_comments` removes only what a browser reads as a comment; markup that could be read two ways is refused (`bundle/html_rules.py`) |
| **Older:** a written link passed as the owner's: a backslash, extra slashes, a tab, a look-alike letter, a second `href`, two numbers run together in a WhatsApp, call or text link, `?to=`/`?bcc=` on an email link, part of the owner's email address, extra recipients on a text link, a `whatsapp://` group or chat code | `_link_claims` reads the address as a browser does and accepts only one plain number or address, each the owner's. A WhatsApp catalogue or message link must be one the owner wrote in full |

## In the dashboard preview
The **"Watch video" button does nothing in the preview**: the preview frame is sandboxed without permission to open a new tab, and that stays. It opens on the published page. (From the frame's settings; not tried in a browser.)

## Verification
- `tests/site_builder/test_video_embeds.py`, written first: 49 of the first 75 failed against an empty converter.
- The 30 test files that exercise this code (bundle scan, engine, grounding, patch, publish): 2,260 pass. Some need Postgres (a throwaway one was used); the form rate-limit tests need a fresh Redis. `ruff`, `black`.
- The safety scan was compared with headless Chromium on 200,000 random hostile fragments: it objected to every one where the browser built a password box, a card field, a script, an event handler, an outside frame, image or form.
- Real players in a local browser with the renderer's real page headers (not staging): YouTube played on the published page (1100 px and 375 px, no sideways scroll) and in a copy of the dashboard's frame; without the player's referrer setting it showed Error 153. Vimeo played on the published page, and in the dashboard frame only with luran-dashboard#195's `allow`. Automated browsers show Vimeo's "Rights issue" unless the copy-protection module is left on.
- **No paid model call was made.** Whether the real model writes the marker when asked is untested.

## Merge and deploy order
1. luran-sites#37, then deploy the renderer by hand. Before it, a Vimeo player is blank on the page.
2. This PR (`develop` deploys itself to staging).
3. luran-dashboard#195, any time. Before it, Vimeo does not play in the preview and no player goes full screen there.

## Roll back
Revert this PR. Pages already saved keep their players. YouTube ones pass the older rule; a site with a Vimeo player would fail the older safety scan at its next edit or publish until the player is removed.

## Follow-ups
- On staging: ask the builder to add a YouTube, a Vimeo and another link; check the marker, the preview, publish, and a phone.
- The publish check warns on a page with videos (heavier than the mobile budget; one Vimeo request refused). It does not block.
- Phone numbers are matched on their last 9 digits (so `0803…` equals `+234803…`), as the whole grounding check always has: a number in another country with the same 9 digits would pass. Closing it needs each business's country.
- A YouTube start time (`t=90`) in the link is not carried into the player.
- In "Select" mode a click on a video plays it instead of selecting the section.
- The first build sees the link only if it is in the request or the owner's recent messages, like any other fact.
