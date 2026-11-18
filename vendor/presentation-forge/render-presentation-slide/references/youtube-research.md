# YouTube research → analysis deck

Use this when the user gives a **subject** and wants to know what people say about it on
YouTube, with the result shown as a presentation (usually HTML).

## 1. Collect transcripts

```bash
python .agents/skills/render-presentation-slide/tools/youtube_research.py \
  --subject "<subject>" --query "<other phrasing>" --query "<another phrasing>" \
  --must-include <word> --days 30 --min-views 1000 --max-videos 12 \
  --out research/<topic-slug>
```

| Flag | Use it for |
|---|---|
| `--subject` | Main search query and the name of the research |
| `--query` | 2–4 other phrasings (product name + "review", "tutorial", "vs <competitor>", creator names) |
| `--must-include` | Words the title must contain. Use it when the subject name is also a common word |
| `--days` | Only recent videos (YouTube's "this week / month / year" filter, then an exact date check) |
| `--min-views` | Drop very small channels when you want the mainstream view |
| `--url` | Add specific videos the user named (always kept, no filters) |
| `--max-videos` | Number of transcripts to collect (default 12) |

Outputs in `--out`:

- `sources.md` — table of the videos that have a transcript (title, channel, date, views, link)
- `transcripts/<id>.txt` — header + transcript in ~30-second paragraphs `[M:SS] text`
- `videos.jsonl` — every video checked, with why it was skipped

Only captions are used, so the run takes seconds per video and needs no speech model.
Videos without English captions come back as `NO-TRANSCRIPT`. Re-running with the same
`--out` reuses transcripts already on disk.

Exit code 2 means no transcript was found: widen `--days`, drop `--must-include`, or add queries.

## 2. Analyse

Read `sources.md` first, then every transcript. Work from the text, not from video titles.

- Group what is said into 4–7 **themes** (what it is, what people like, what people doubt,
  how it compares, what is new).
- For each theme, note **who says it** (channel) and **how many** videos say it.
- Keep **critical voices** visible, even when they are fewer.
- Quote short exact phrases with their timestamp, e.g. *"…"* — Channel, [12:40].
- Separate **claims** (a creator says it is faster) from **shown evidence** (a demo or a measurement in the video).
- Note the date range and the number of videos, so the reader knows how wide the sample is.

## 3. Build the deck

Author `deck.json` as usual (layouts in `references/layouts.md`). A good shape:

1. `title` — subject, date range, "N videos analysed"
2. `key_points` / `stats` — the 3–4 main findings
3. one slide per theme (`explain_split`, `comparison`, `quote`, `icon_grid`)
4. `table` — sources (from `sources.md`: title, channel, date, views)
5. `checklist` or `key_points` — what it means for the audience

Every finding slide names its sources in `notes` (channel + video title). Then render:

```bash
python .agents/skills/render-presentation-slide/tools/render_html.py \
  research/<topic-slug>/deck.json -o research/<topic-slug>/deck.html --theme custom
```

## Network

TLS is checked with the operating system's trust store (`truststore`), so it works behind a
company proxy that installs its own root certificate. `--insecure` turns checks off. Use it
only if the trust-store path fails, and say so to the user.
