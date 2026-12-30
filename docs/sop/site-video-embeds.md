# SOP: video on chat-built sites

**Date:** 2026-12-30 · **Branch:** `feature/site-video` → `develop` · **Companions:** luran-sites#37 (page policy, deploy by hand) · luran-dashboard#195 (preview frame, into `staging`) · No migration, no endpoint or API shape change (so no FE guide change)

## What shipped
| The owner pastes in chat | Visitors get |
|---|---|
| a YouTube link (watch, `youtu.be`, shorts, live, embed) | the video plays on the page |
| a Vimeo link (plain, unlisted with its hash, player, channel, group) | the video plays on the page |
| any other web link | a "Watch video" button that opens it; nothing is embedded |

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
| Who builds the address | Code, from a validated id (YouTube: 11 characters; Vimeo: digits, optional hex hash). Nothing else from the link reaches a player |
| Hosts | Matched exactly: `youtube.com.evil.test` is just "another link", so a button |
| The gate | Still the safety scan. `is_frame_allowed` (`bundle/urls.py`) takes `www.youtube-nocookie.com/embed/<id>`, `player.vimeo.com/video/<digits>` and Google Maps only. The YouTube rule was tightened from "any path on the host" |
| A video the owner never gave | Refused as an ungrounded claim of kind `video` (`engine/grounding.py`): the id (or the link) must be in the owner's own words. Without this the model could put a stranger's video on a business site |
| Player | Responsive 16:9 (shorts 9:16, max 360 px), `title` for screen readers ("Video" when none), lazy loaded, full screen allowed |
| Referrer | `referrerpolicy="strict-origin-when-cross-origin"` on the player. The preview page sends none, and YouTube then shows "Error 153" |
| Button words | "Watch video", or the marker's `data-label` for a site in another language |
| Editing | The marker is kept in the stored page, so changing its link changes the player; a second pass changes nothing |
| Model habit | An `<iframe>` with a YouTube or Vimeo link that the model writes anyway is converted the same way |
| Rejected | A new `<luran-video>` part drawn by the renderer: it needs a renderer release for every change, and the scan and preview would need it too |

Prompt: a "Video" section in `engine/prompts/design_guide.md`, plus one line in the edit rules.

## Verification
- `tests/site_builder/test_video_embeds.py` (75, written first: 49 failed against an empty converter).
- The existing bundle-scan, patch, contract, engine, grounding, sample, design and motion tests: 1,652 pass with the new ones (some need Postgres; a throwaway one was used). `ruff`, `black`.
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
- A YouTube start time (`t=90`) in the link is not carried into the player.
- In "Select" mode a click on a video plays it instead of selecting the section.
- The first build sees the link only if it is in the request or the owner's recent messages, like any other fact.
