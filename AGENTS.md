# Uposatha video planning

This project prepares Metta Parisa Uposatha meeting videos, including thematic recordings for special observances. `README.md` describes the media generator and organizer.

## Public repository

- Keep actual schedules, the talk bucket, and playback history under `planning/`. Keep calendar scans, photos, audio, video, and rendered outputs in their local ignored folders.
- Publish source code and documentation. Review the paths and diff staged for a commit. Keep private paths, meeting links, credentials, and local settings out of Git.

## Annual calendar

- Use the Dhammayut order's observance dates. Use the group's printed calendar or its published Dhammayut equivalent. If the source is photographed, check the moon symbols visually after OCR. Keep all four lunar phases, check the Gregorian weekdays, and retain the printed observance names.
- Save each calendar in `planning/<year>/dates.txt`. Use `planning/talk-buckets.txt` for both talk pools and every year's assignments and playback history. Add a `[YYYY]` section when planning a new year.
- Include Magha Puja, Visākha Pūjā, Āsāḷha Pūjā and Ānāpānasati Day. Fill each date with a matching talk from `[Special observance pool]`. Keep one main recording per observance per recording year and confirm the occasion from the archive title or transcript.
- Render and file a full year with the bucket-based command below. It uses each row's explicit meeting date and file prefix. The legacy organizer skips the four special observances.

## Render a year

Run this from the project root after filling the corresponding section in `planning/talk-buckets.txt`.

```sh
python3 scripts/render_year.py 2028
```

- Use `python3 scripts/render_year.py 2028 --check` to validate the bucket and inspect existing outputs before rendering. The command checks the year's `dates.txt` when present.
- The renderer uses the prepared MP3 if its filename matches the assigned prefix, title and source date. For other scheduled rows it fetches the MP3 URL from the bucket and caches the audio for retries. Put a `CARRY_OVER` MP4 at the project root with its assigned prefix followed by `_`.
- The command shuffles photos by year, rotates chants every four new videos in meeting-date order, checks audio and video, and files the results in `_organized/YYYY-MM-DD/`. A rerun checks matching dated MP4s and fills empty dates. Use `--workers 1` to render one at a time.

## Talk rotation

- Use `[Meditations pool]` for regular dates, starting with *Meditations 2*. Check the publisher's catalog for newly released volumes when preparing a later year. Add new chapters with their book source and verified recording links.
- Count the regular slots after reserving the special observances and any confirmed unused carry-over video. Divide the remaining slots among the active volumes. Keep the counts as even as supplies allow, rotate the smaller allotments, and interleave older and newer volumes. Rebalance as individual volumes run low.
- Select `AVAILABLE` entries. Treat the earlier themed collections as previously used unless the group's history shows otherwise. Confirm which recording was used before releasing a `POSSIBLE_REPEAT`. Hold `NOT_FOUND` and `LINK_UNVERIFIED` entries until a matching MP3 is verified.
- Identify recordings by archive page and direct MP3 URL. A chapter ID identifies the book entry. If a title or date varies, compare the transcripts or use the publisher's cross-link. Keep a recording shared by both pools in the special observance pool with its book provenance.

## Assignments and playback

- Check all year sections for the recording before selecting it. Exclude recordings already scheduled or played, including carry-overs. Check aliases and alternate copies when needed.
- Move each selected row from its pool into the correct year section. Retain its source date, title, links, chapter ID and notes where available. Add the meeting date, status, file prefix and observance where applicable. Use the assigned prefix in the video filename. Slot order follows meeting dates.
- Mark a recording `PLAYED` after playback is confirmed and keep the dated row as history. For a cancelled assignment, confirm that the recording was unused before returning it to its pool and clearing the active assignment. Note the reason if the date remains empty.
- Before rendering, check that every calendar date has one unique recording and file prefix, that each special talk matches its observance, and that selected recordings are absent from the pools. Check the MP3 links again and preview audio in a sample render.
