# 13 · Media and content pipelines: video, voice, YouTube

> The team produces narrated courses, stick-figure stories, Shorts and demo videos from code:
>
> - scripts become TTS clips (ElevenLabs)
> - scenes are rendered by anim-engine or canvas code
> - ffmpeg mixes and joins
> - a `publish.md` carries the title, description, chapters and captions to YouTube
> - a companion site (browser-tools) adds SEO work
>
> This chapter explains what is beneath those pipelines: containers and streams, stream copy versus re-encode, loudness, caption timing, TTS caches, and speech-to-text.
>
> It matters for LLM-assisted work because the model can neither watch nor hear the output. It can only measure it. Every lesson here is a way to turn "it rendered" into checked facts, to spend paid TTS credits once, and to keep what the video *says* true.

## Mental models

### A video file is a container of streams; logs report process facts, not media facts

An MP4 is a container. Inside are streams: usually one H.264 video stream and one AAC audio stream,
sometimes subtitle streams. Each stream has parameters (codec, profile, resolution, frame rate,
pixel format, sample rate, channels, time base) and timestamped packets. A side index (the `moov`
atom) says where every packet is. Most encoders write `moov` at the end, so a render that was
killed half-way leaves a file that exists, has a plausible size, and does not play: `moov atom not
found`.

A render log tells you how long the *process* took (1105 s of wall time), not how long the *video*
is (1049 s). To learn media facts, ask the file:

```bash
ffprobe -v error -show_entries stream=codec_type,codec_name,width,height,r_frame_rate:format=duration -of compact out.mp4
ffmpeg -v error -i out.mp4 -f null -          # full decode: proves every packet is readable
```

Captions are either *burned in* (pixels in the frame) or *soft* (a subtitle stream, or a sidecar
`.srt` that the player loads by matching file name). They look the same on screen.

### Stream copy versus re-encode, and why joins need identical parameters

```
re-encode:   packets --decode--> raw frames --filter--> encode --> new packets   (slow, lossy, flexible)
stream copy: packets ----------------------------------------> same packets      (instant, lossless, rigid)
```

`-c copy` moves compressed packets without touching them. It is instant and bit-exact, but it
cannot change anything about the stream. The concat demuxer (`-f concat -i list.txt -c copy`) just
plays packets from file after file, so every file must have identical stream parameters: codec,
profile, resolution, fps, pix_fmt, SAR, audio rate and channel layout. When you need to add a new
clip to a long finished video, re-encode only the new clip to match the long one, then stream-copy
the join.

Captions and chapters are absolute timestamps. After a join, every cue in part N moves by the sum of
the *measured* durations of parts 1..N-1. Planned or estimated lengths are always slightly wrong,
and the error accumulates towards the end of a multi-hour film.

### Loudness is perceived, and platforms normalise it

Sample peak (the largest sample value) says little about how loud audio sounds. EBU R128 measures
*integrated loudness* in LUFS, weighted the way ears hear, plus *true peak* in dBTP (the peak after
reconstruction between samples). Platforms turn loud uploads down to a target. A mix that is too
loud gets quieter and keeps its squashed dynamics; one too quiet sounds weak beside other videos.
The channel's targets were about -16 LUFS for Shorts with true peak under -1 dBTP, and the long
courses sat around -17 to -21. `ebur128` and `loudnorm` measure and correct it.

### Two texts per line: what is shown and what is spoken

A TTS engine guesses how to say `sha256`, `C#`, `useMemo` or `...404`. Captions must still show
the real spelling. So each narration line has two forms:

```
written text  --> captions (.srt), on-screen chips, the publish description
      |
      +-- pronunciation map (ordered regex / lexicon) --> spoken text --> TTS --> clip
                                                               |
                                              word timings --> scene anchors (T.word)
```

Animation anchors key on words in the *spoken* form, because that is what the timing data contains.
So any narration edit is an API change for the scenes that animate it.

### A content-addressed TTS cache: whatever is in the key costs money to change

Clips are cached by a hash of (spoken text, voice, settings such as speed). Consequences:

- Changes that only affect timing (pauses, holds, cue offsets, mixing) re-use every clip for free.
- Changing a line's text re-bills only that line.
- Changing speed or voice re-bills *everything*.
- You can voice most of a script before the last data arrives, then voice the rest later.

So proofread and fact-check the whole script before the first paid run, decide re-billing knobs
(speed, voice) on a single calibration video, and tune free knobs afterwards.

### The agent cannot watch or listen, so it needs stand-ins, and an honest "not verified" list

| Human check | Stand-in the agent can run |
|---|---|
| Watch it | Stills per narration beat tiled into a contact sheet; frames decoded from the final MP4 |
| Listen for misreads | Speech-to-text (Whisper) of each clip, diffed against the script |
| Hear repeats or long gaps | Clip duration vs expected duration; `silencedetect` |
| Hear loudness | `ebur128`, `volumedetect` |
| Check sync at the end | Audio vs video stream duration; last cue vs file length |

These catch a lot, but not everything (pronunciation quality, real-device playback). The report must
say what was verified with numbers and what a human still has to check.

### Whisper wants 16 kHz mono float samples

Whisper-family models consume 16 kHz mono audio as float32 samples in [-1, 1]. Libraries such as
faster-whisper wrap a decoder (PyAV) to get there, and that wrapper is the fragile part. Decoding with
ffmpeg yourself and passing a numpy array removes it. On CPU, cost is driven by model size, beam
width, conditioning on previous text, and silence; int8 quantisation, greedy decoding and a VAD
filter cut it a lot.

## Lessons

### Verifying rendered output

#### "Rendered" is not "done": check streams, duration, loudness, captions and frames

**Seen in:** course-videos, story-channel, lab presentations (every episode, across projects)

**What happened:** A voiced 17-minute episode finished. The render log said 1105 s, which is wall
time, not the video's length. A frame at 400 s showed an empty panel.

**What's beneath:** A render can succeed with missing audio, a broken scene, captions out of sync or
clipped loudness. Each property needs its own probe. Dense sampling around an anomaly tells a
transition apart from a defect.

**Fix:**
```bash
ffprobe -v error -show_entries stream=codec_type,codec_name,width,height,r_frame_rate:format=duration -of compact video.mp4
ffmpeg -i video.mp4 -af volumedetect -f null - 2>&1 | grep -E 'mean_volume|max_volume'
ffmpeg -ss 400 -i video.mp4 -frames:v 1 -vf scale=640:-1 f400.png
```
Compare audio and video stream durations. Count SRT cues against narration lines (150/150). Sample
frames every 30–100 s into a contact sheet. The empty panel was re-checked at 399, 400.5, 401.5, 403
and 405 s: a scene opening during a caption gap, not a bug.

**Rule:** Do not call a video done until streams, length, loudness, caption coverage and a frame sheet are checked.

#### Look at the output: stills sheets first, then frames decoded from the final MP4

**Seen in:** riddle-channel, story-channel, hobby-os demo (several times, across projects)

**What happened:** "The torch and gun is missing?" The draft had passed the model's own review.
Other videos had overlapping labels, a ruler magnified mid-zoom, a shovel poking into a headline.

**What's beneath:** Layout bugs in generated animation depend on time; they are invisible in code.
The model can only see images it renders and reads back. Cropping showed the torch was drawn but
hidden behind a head and too small, so it read as a phone; the pistol was never drawn at all. The
encoded file can also differ from the stills (encoder artefacts, real timing).

**Fix:** Render one still per narration beat, tile them into a contact sheet (PIL, or ffmpeg's
`tile`/`xstack` when PIL is missing), read the PNG, crop suspicious regions. Print a prop's x, y,
scale with a temporary `DBG=1` flag, then remove it. After the final render, decode frames from the
MP4 at key moments and look again.

**Rule:** Check every prop the script mentions in a still at the line that mentions it, then re-check on the encoded file.

**Working with the LLM:** This loop caught 3–5 real layout bugs per video that would otherwise have
shipped as "done". Make it part of the definition of done.

#### Every completion report lists what was verified, what was not, and known inconsistencies

**Seen in:** lab presentations, story-channel, course-videos (several times)

**What happened:** An 84 s narrated product video and decks checked only in headless Chromium.

**What's beneath:** The model can inspect frames and numbers but cannot hear audio or see playback
on the target device. "Done and verified" would overstate what was checked.

**Fix:** Report the facts with numbers (1920x1080, 30 fps, H.264+AAC, -19.6 LUFS, no clipping) and
what the human must check: pronunciation of spelled-out names, card timing estimated from clip
lengths, loudness below YouTube's typical target, "not run on a real presentation laptop", "not
watched end to end", "I did not listen to them". Also flag content mismatches: a thumbnail date the
video never states, a leftover `[BETA SIGN-UP LINK]` placeholder.

**Rule:** Verified (with evidence) + unverified (with what to check) + known inconsistencies, every time.

**Working with the LLM:** The model declined to put "100% Linux compatible" into a video because
the repo README only supported "your Linux software runs unchanged", and told the user so they
could overrule. Ground claims in the source, not the brief's adjectives.

#### An interrupted render leaves an MP4 that exists but does not play

**Seen in:** story-channel (once)

**What happened:** After a disconnect, the draft MP4 was on disk, but ffmpeg said `moov atom not
found … Invalid data found when processing input`.

**What's beneath:** See the container mental model: the index is written last.

**Fix:** Inventory first: `git status`, the diff, file times, `pgrep` for render and ffmpeg
processes, a sample contact sheet. Commit the finished work, re-render in the background, then
confirm with `ffprobe` and a full `-f null` decode.

**Rule:** After a crash or disconnect, check what is on disk and what is running before resuming; a
file that exists is not a file that decodes.

#### Answer "is this in the video?" by inspecting streams and a raw frame

**Seen in:** course-videos (once)

**What happened:** The user saw large narration text in their player and asked if it was part of the video.

**What's beneath:** Desktop players auto-load an `.srt` with the same base name and draw it in their
own style. The MP4 had only video and audio streams.

**Fix:** `ffprobe -show_entries stream=index,codec_type` (no subtitle stream) and a frame extracted
from the MP4 (clean). On YouTube, upload the `.srt` as a caption track.

**Rule:** Prove what is in a file with ffprobe and a decoded frame, not by guessing.

#### Regression-test a renderer upgrade with per-frame hashes of approved outputs

**Seen in:** riddle-channel (once)

**What happened:** A project pinned anim-engine `^0.82.0` and required approved videos to stay unchanged.
The upgrade target was 0.127.1.

**What's beneath:** "Unchanged" is only a claim until you measure it. Per-frame hashes make it
exact and locate any change.

**Fix:** Re-render three approved episodes on the old version and prove the baseline reproduces
(`ffmpeg -i v.mp4 -map 0:v -f framemd5 -`: "978 frames, differing 0"). Upgrade with
`--save-exact`, re-render, diff hashes. Two were identical; one differed in frames 507–749, and a
crop showed the walk cycle's arm hanging more naturally (a known improvement). Restore the
re-rendered files and delete stray outputs so only intended changes are committed.

**Rule:** Prove determinism on the old version before diffing the new one.

### ffmpeg mechanics

#### Prepend or append a clip: conform only the new clip, stream-copy the long video, prove it unchanged

**Seen in:** course-videos (several times; became a standing CLAUDE.md rule)

**What happened:** A 2:03 camera intro had to go in front of a 58:29 course, with "no changes to
existing video". The take was a full-screen 1280x720 30 fps recording with the webcam in a small
box; the course was 1920x1080 24 fps H.264 High yuv420p, AAC 48 kHz, about -17 LUFS.

**What's beneath:** Concat with `-c copy` needs identical stream parameters, so the intro had to
match the course exactly. Re-encoding the course would cost an hour and a generation of quality.
Captions and chapters move by the intro's exact length, and YouTube needs the first chapter at 0:00.

**Fix:** `add_intro.py`: read the course's x264 settings from the encoder SEI
(`strings video.mp4 | grep 'x264 - core'`); find the webcam box by scanning pixel luminance, crop it
onto a framed card; transcribe the intro with faster-whisper (domain terms in `initial_prompt`), trim
lead silence and long pauses; re-encode only the intro to the course's parameters and `loudnorm` to
-17 LUFS; concat with `-c copy`; shift the SRT by the intro length; add `0:00 Intro`. Checks: packet
checksums prove the course part is bit-identical, intro audio and video lengths agree within 0.02 s,
and the join decodes with no errors. Two speech-to-text errors were fixed by hand ("PRDTs" →
"CRDTs").

**Rule:** Conform the new clip to the existing file's exact stream parameters and loudness, then
stream-copy. For a camera take, record the capture device only, not the display.

#### Join parts losslessly, and compute every offset from measured durations

**Seen in:** course-videos, story-channel, tutorial-channel (several times: joins of 38 min to 5:50:21)

**What happened:** Full-course and multi-part films: 7 episodes (1:16:38), 5 parts (3:21:15), 11
lectures (1:06:18, 1,749 cues), 8 parts (5:50:21, 7,904 cues).

**What's beneath:** See the stream-copy mental model. Estimates are always slightly off, and the
error compounds; drift shows at the *end* of a long concat, not at the first seam. A single
timestamp warning at a join is a common side effect of stream-copy concat and is harmless if totals
and stream durations still match. A single-frame md5 comparison failed even on a known-good part
because seeking is imprecise; comparing per-frame hashes over a window worked.

**Fix:**
```bash
ffprobe each part   # codec, profile, size, fps, pix_fmt, audio rate/channels, time base must match
ffmpeg -f concat -safe 0 -i list.txt -c copy full.mp4
```
Offset each part's SRT cues and chapters by the cumulative *ffprobe* durations, renumber cues,
prefix the first chapter of each part (`PART n: name`). Check seams (part 1 end = part 2 start),
audio vs video end within a few hundredths of a second, last cue vs file length. Keep a re-runnable
`build.py` that picks each part's newest version, with a note: if a part re-renders, rebuild the full cut.

**Rule:** Offsets come from measured durations, never planned ones; check the end, not only the seams.

**Working with the LLM:** A check that fails on the known-good case is testing the tool, not the data.

#### Write absolute paths into ffmpeg concat lists, and create output directories yourself

**Seen in:** story-channel, hobby-os (twice)

**What happened:** A list in `/tmp` with relative `file '...'` lines failed: `Impossible to open
'/tmp/videos/...png'`. Elsewhere, `Could not open file sheet/...`.

**What's beneath:** The concat demuxer resolves relative paths against the *list file's* folder, not
the working directory. ffmpeg also never creates output directories.

**Fix:** Write absolute paths (with `-safe 0`), and `mkdir -p` the output folder first.

**Rule:** Absolute paths in concat lists; create output dirs before ffmpeg runs.

#### Format numbers before putting them into ffmpeg filter strings

**Seen in:** story-channel (once)

**What happened:** `Unable to parse "st" option value "1.6653345369377348e-16" as duration`.

**What's beneath:** A computed duration came out near zero; JavaScript printed it in exponent
notation, which ffmpeg's option parser rejects.

**Fix:** Clamp to a sane minimum (`Math.max(0.6, d)`) and format with `toFixed()`.

**Rule:** Never pass raw floats into CLI filter strings.

#### On ffmpeg 7, `-vsync` is gone: use `-fps_mode`

**Seen in:** story-channel (once)

**What happened:** `Unrecognized option 'vsync'. Error splitting the argument list`.

**Fix:** `-fps_mode vfr` with a `select=` filter.

**Rule:** When an old flag fails, check `ffmpeg -version`; models often suggest flags from older releases.

#### Turn "make it like X" into measured numbers and a reusable kit

**Seen in:** course-videos (twice)

**What happened:** The user wanted Shorts in a well-known explainer channel's style, and pacing
targets from reference videos.

**What's beneath:** The `scene` score in ffmpeg is a frame-to-frame difference; a threshold around
0.3 catches hard cuts but not ordinary motion.

**Fix:**
```bash
ffmpeg -i ref.mp4 -vf "select='gt(scene,0.3)',showinfo" -an -f null - 2>&1 | grep -c pts_time
```
15 references gave 69–78 s length and 5–13 cuts; the long-form reference had one cut per 4.7 s.
Frame grids were studied for palette and composition, without copying art. The findings became a
module (`cosmic.py`), an `sfx.py` hook and `docs/cosmic-style.md`, referenced from `AGENT.md`.

**Rule:** Measure references (length, cut rate, loudness), codify them as a kit, and register it in the agent instructions.

**Working with the LLM:** Asked about the channel's niche, the model said it had not opened the page
and was answering from memory. Looking at frames also showed one "reference" was a statement video,
not an explainer, so it waited for the transcript before describing it.

#### Background jobs that share a build folder clobber each other; stopping a parent leaves ffmpeg running

**Seen in:** story-channel (recurring: three separate times), crm-saas (once)

**What happened:** A full render failed with `anim-engine: ffmpeg stopped before all frames were
written`. A render "kept going after I tried to stop it". A forgotten Whisper job hogged the CPU.
Wait loops (`until pgrep ...`) were left running after the work finished.

**What's beneath:** The model's own frame check, a chapter-timing script, and even importing the
scenes module to read chapter times all rewrote the part's build audio while the full render was
encoding it. Killing the `node` parent does not kill its `ffmpeg -f rawvideo ... -i -` children.

**Fix:** Wait with `until ! pgrep -f "render.mjs ..."; do sleep 20; done` before re-rendering. Find
leftovers with `pgrep -a ffmpeg`, check each one's command, kill by PID. Stop stale jobs. Own the
mistake in the report.

**Rule:** One writer per `build/` folder at a time; after stopping a pipeline, check for orphaned children; clean up your own watchers.

#### Record demo footage by scripting the input and waiting on log lines, not sleeps

**Seen in:** hobby-os (once)

**What happened:** A 1:48 "real OS in action" video for X: `record-demo.py` boots the VM like the
test harness, drives keys and mouse via QMP, saves frames and a `tour.json`; `make-video.py` adds
captions, cards and a silent AAC track.

**What's beneath:** Scripted input and a pinned clock make real footage deterministic. Three
failures came from timing and assumptions: an editor retitles itself while closing, so waiting for
its exact title never matched; fast per-character typing dropped a quote; the file manager has no
End key.

**Fix:** Wait for any `window closed:` line; reuse the test suite's batched `type_keys` ("reliable at
speed"); grep the app's key handling before guessing. Fix captions to describe what is on screen.
Commit the scripts, not the MP4.

**Rule:** Reuse the test harness's proven input helpers, and synchronise on events, not delays.

### Text-to-speech: pronunciation, captions and anchors

#### Keep a written form for captions and a spoken form for TTS, derived by an ordered rule table

**Seen in:** course-videos, tutorial-channel (several times, across projects)

**What happened:** Narration full of identifiers (`createOptimisticStore`, `sha256`, `argon2id`,
`C#`, `XAML`, `GOMAXPROCS`, `SIGTERM`) was misread. Going the other way, a reviewer saw the caption
"apropo" instead of `apropos`; a regex scan found 34 lines written in spoken form ("P W D", "dot T X
T", "dash dash") that would have shown in captions.

**What's beneath:** See "Two texts per line". If you respell the script, captions show the
respelling. If you don't, TTS guesses. Rules must be ordered so specific patterns win over general
ones (`argon2id` before `argon2`), with word boundaries so they do not fire inside other words.

**Fix:** Author lines in written form. One global, ordered table applies only to the spoken text:
```python
SAY = [
    (r"\bargon2id\b", "argon two I D"),
    (r"\bsha256\b",   "S H A two fifty six"),
    (r"\bSQLite\b",   "S Q lite"),
    (r"\.\.\.404",    "dot dot dot four oh four"),
]
```
Where a line needs a hand-written form, use `{"text": "...C#...", "spoken": "...C sharp..."}`, and a
caption override table that asserts each override points at a real line. Scan scripts for
spelled-out tokens before rendering captions, and for identifiers the table does not cover before voicing.

**Rule:** Write lines in written form; derive spoken forms by rule; never let respellings reach captions.

#### Narration text is an API: re-check scene anchors and checks after every edit

**Seen in:** course-videos (several times)

**What happened:** After five lines were corrected, the stills render failed: `Error: line 3: no
"any string" #0 in "It works for other string variables too..."`, and `narration check failed:
cold: the narration says the stop time and exit code`. Earlier, anchors on `HStack` failed because
the spoken form was "H Stack".

**What's beneath:** Scenes key animation on exact words of the spoken line (`T.word(i, 'phrase')`),
and load-time checks assert phrases. An edit silently invalidates both until the next render.

**Fix:** After any narration edit, grep chapter modules for `T.word(` on that line, and import every
chapter (`node -e "import('./chNN.mjs')"`) to run the checks before rendering.

**Rule:** Search anchors in the spoken form, and run the load-time checks after every script change.

#### Judge pronunciation in the voice that ships, in a sentence, against the raw token first

**Seen in:** tutorial-channel (several times)

**What happened:** On the user's voice clone: "useMemo" came out as "use-e-memo", "async" as
"ay-sync", "await" with a pause ("uh-wait"), and "API" with a wrong first letter when said alone.
Respellings written for the free local draft engine misfired on the clone.

**What's beneath:** Each engine tokenises differently, so lexicon entries do not transfer between
engines. A hyphen inside a respelling creates an audible pause. A lone "A" invites the article sound;
narration never says "API" alone, so the isolated failure was a false alarm.

**Fix:** Cut variants per word into dated `tests/<word>-<date>/` folders with the lexicon temporarily
disabled, including the raw token, so the user hears true alternatives; test in sentences ("The A P
I returns the data."). Check the TTS credit quota first; candidates are cached per sentence hash, so
re-cuts are free. Change entries only after the user's ear decides.

**Rule:** Often the best lexicon entry is no entry; avoid hyphens in respellings; test words in context in the production voice.

#### Record each pronunciation decision, revise word families together, change only what was heard wrong

**Seen in:** tutorial-channel (several times)

**What happened:** Verdicts: useMemo → "use Memo", async → "a-sink" (revising an earlier ruling),
await → entry removed (the raw token was right; the hyphen caused the pause).

**Fix:** For each settlement: assert the old value, update `lexicon.json` with a dated note, copy the
approved take to `final/`, update the archive index and memory. Move whole families together
(`Async`, `async/await`, `asyncio`) and confirm with `--pronounce`. Do not change `useState` "for
consistency", since nobody heard it wrong. Confirm in a shipped `.srt` that respellings never leak
into subtitles.

**Rule:** Removals and "no change" are recorded decisions too; verify the written path in real output.

#### Verify TTS by speech-to-text, cheapest check first

**Seen in:** riddle-channel, story-channel (recurring across many sets and films)

**What happened:** ElevenLabs audio tags like `[amused]` were sometimes spoken. A short "Guess!"
sounded like "Yes!". In one film, 19 of 462 clips repeated a line or spoke the scene note inside a
long tag ("a tiffin in hand"). A "final" part had 6 such faults.

**What's beneath:** TTS models sometimes read tags as text, blur one-syllable lines, or loop.
Delivery tags long enough to describe a scene (`[imitating a stern ... in a crowded bank hall]`) make
this much more likely. The agent cannot listen, so ASR is its ear. But ASR is noisy too: sentence
breaks and Hindi word counting produced false positives that wasted re-voices.

**Fix:** A ladder from cheap to expensive:
1. Duration ratio: flag clips far longer than the line predicts (28 of 462).
2. Transcribe only flagged clips with a small Whisper model; compare words with the script.
3. Confirm doubtful ones with a larger model (it confirmed a doubled "घंटी").
4. Only then re-voice, with short delivery-only tags (`[softly, clear]`); the cache serves the rest.
Put the fixed tags in the generator (`script-src.py`), not only in the generated `script.json`, and
wait for voicing to finish before regenerating so the two do not race. Tell the user which earlier
"final" must not be uploaded. Avoid one-word lines.

**Rule:** Keep TTS tags to delivery only; after every paid voicing run, run the duration check and transcript diff; fix the generator.

#### Ellipses and counts make TTS pause far longer than drafts predict

**Seen in:** story-channel (once)

**What happened:** A Short grew from 68 s to 76 s when voiced. The hook's "तीन… दो… एक…" clip ran
7.4 s, so the splash landed at 0:14 instead of about 0:06.

**Fix:** Find the clip in the TTS cache, run `ffmpeg -i clip.mp3 -af silencedetect -f null -` to see
the gaps, re-voice only that line with a quick, nervous direction (3.4 s). Re-check stills at the new
timing and update chapters. New SFX went into the shared `assets/sfx/catalog.json`.

**Rule:** Check hook timing after voicing; the first seconds decide whether a Short is watched.

### TTS cost, pace and configuration

#### Know what is in the TTS cache key; it decides what re-bills

**Seen in:** course-videos, tutorial-channel (several times)

**What happened:** The user asked to add pauses and re-render seven episodes. Elsewhere, three lines
waited for recordings while 177 were final. Elsewhere, a re-narration at a new speed would re-bill
about 15,400 credits.

**What's beneath:** See the cache mental model. Pauses and holds are not in the key; speed is.

**Fix:** Before re-rendering, confirm every line's clip key is already in the voice manifest (no new
credits). Voice the 177 final lines now, render stills without the pending scenes, voice the rest
when data arrives. Before any paid run, print the full narration and fix it, and run the tool's
dry-run cost estimate.

**Rule:** Proofread the whole script before paid TTS; spend credits only on what changed.

#### Answer "too fast?" with measurements against something the user already approved

**Seen in:** course-videos (once; the preference now carries across projects via memory)

**What happened:** "Is it too fast, are there pauses?"

**What's beneath:** "Too fast" can mean speaking rate or reading time. Speaking rate was about 160
wpm, the same as approved earlier courses; gaps were 0.5–0.8 s. The real weakness was reading time:
a new code panel got 0.5 s before the next line. The voice was already at 0.8 speed, near the floor
of 0.7.

**Fix:** Change timing, not audio. Raise pauses in `script.json`, add ~0.5 s holds after lines in
code and demo scenes, and trim cue ends by exactly that padding so captions clear and mouths close
during the hold. Check a frame inside a hold, re-render all seven in one job, and keep old outputs
in `build/prev-pacing/`.

**Rule:** Coding tutorials need reading holds after code reveals, not slower speech.

**Working with the LLM:** The model measured first, compared with approved work, named the one real
weakness, and proposed before acting. Ask for that sequence.

#### When a setting change does little, trace it to the outgoing request; when asked what a past render used, measure the artifact

**Seen in:** course-videos, tutorial-channel (several times)

**What happened:** `EL_SPEED = 0.95` in a Short's scene file changed runtime only from 91.7 to 89.0
s. In another project, `.env` said 0.90 and memory notes said 0.80.

**What's beneath:** The voice module read speed from `.env` (`TTS_SPEED`), and clips were cached; a
per-episode variable only matters if the code passes it into `voice_settings` and the cache key. A
config file shows today's value, not the value a past render used.

**Fix:** Grep the client for where `speed` enters the request; confirm in the log line after the fix.
For the past render, compare `stat` times of `.env` and `timings.json` and compute wpm and silence
ratio from the timings: it was narrated at 0.80 (161 wpm) and `.env` was changed afterwards. Explain
the precedence chain (`--speed` flag > script front matter > `.env` > fallback) and prefer a
per-course front-matter override over global config.

**Rule:** Trust measurements of the output over configuration files.

#### Calibrate estimates and settings on one real run before producing the batch

**Seen in:** story-channel, tutorial-channel (several times)

**What happened:** A draft estimator (a + b × characters) said a 40-minute film script would run 18
minutes. A course was to be produced at speed 0.85.

**What's beneath:** Estimators drift from real voices (here, real voices ran about 10% longer), and
draft engines pace differently from the production voice. Format thresholds (3:00 for Shorts, a
40-minute minimum) need a margin.

**Fix:** Fit the estimator to the last film's actual durations; re-measure after each stage; label
which numbers are estimates. For the course: dry-run cost, produce lecture 1 (9:13 vs draft 11:00),
ask about pace, pronunciation and sync; after "pace is good", chain the remaining lectures in one
serial job that stops loudly at the first failure. When measurement shows the *targets* were bad
estimates, retime the targets rather than cutting content.

**Rule:** One calibration render before a batch; fix re-billing knobs before spending, free knobs after.

#### Do not invent a cheaper intermediate step the user did not ask for

**Seen in:** course-videos (once; contrasts with an earlier tutorial-channel session)

**What happened:** The model timed a long video with the free local Kokoro voice "to save credits".
The user rejected it and a memory was saved: never use Kokoro, not even for drafts; verify facts
first, then narrate once with ElevenLabs. A leftover Kokoro `.srt` had to be deleted so it would not ship.

**What's beneath:** Draft voices pace differently, so timing checks on them do not carry over, and
they leave stray artifacts. (An earlier course did use Kokoro drafts for pacing; the preference
changed later. Follow the current memory.)

**Rule:** Use the pipeline's canonical path; check saved preferences before optimising cost.

#### Layered character voices: validate the voice ID with one take, trim dead air, make overlap a hard error

**Seen in:** tutorial-channel (several times)

**What happened:** Character lines (Python, Go, Node, "Pip") in a second voice, slotted into the
narrator's pauses, because `tts.py` supports one voice per script and caps pauses at 5 s. The voice
ID came from memory because the API key could not list voices. The exporter refused clips: "'Pause
here. Type mkdir learn-go.' is 3.71s, the gap is 3.35s".

**Fix:** Generate one `--say` test clip to confirm the ID returns audio. Measure each clip against
the narrator's word timings (one would clip the next word by 0.1 s, so it moved 0.25 s earlier).
Trim leading and trailing silence (`silencedetect=noise=-45dB:d=0.08`), lengthen only pauses that
still do not fit, and confirm presence after render with `volumedetect`. Re-walk every frame on the
real clock (faster narration meant a walk-in no longer finished before "Hi! I'm Pip").

**Rule:** Spend a few credits to validate unverified IDs before a batch; overlap between voice tracks is an export error.

#### When you extend a script format, update every tool that parses it, and encode downstream limits upstream

**Seen in:** tutorial-channel (once)

**What happened:** New `@pause 2.6 pip "..."` lines. Neither script linter stripped `@pause` lines
(harmless while they held only a number). Once stripped, hidden filler openers appeared.

**Fix:** Add `@pause.*` to both linters' directive regex. An export validator encodes the TTS tool's
rules: a trailing `@pause` at a scene end is dropped, pauses over 5 s are capped, each character line
must fit its pause.

**Rule:** Downstream tool limits become upstream validation errors.

### Transcription

#### Decode audio with ffmpeg and hand Whisper a float32 array

**Seen in:** riddle-channel, course-videos (several times, across projects)

**What happened:** Tracebacks from `faster_whisper/audio.py decode_audio -> av.open(...)`, and
`TypeError: open() got an unexpected keyword argument 'metadata_errors'` from PyAV.

**What's beneath:** faster-whisper decodes through PyAV. Some files fail there, and a newer PyAV
rejected an argument that faster-whisper passed (version skew between two libraries). The model only
needs 16 kHz mono float32 samples.

**Fix:**
```bash
ffmpeg -i in.mp4 -vn -ac 1 -ar 16000 -f f32le audio.f32
```
```python
audio = np.fromfile("audio.f32", np.float32)
segments, info = model.transcribe(audio)
```
(`soundfile` loading a 16 kHz WAV as float32 also works.)

**Rule:** In ASR pipelines, decode yourself; do not pin library versions mid-task to fix a decoder.

#### Transcribing long recordings on a busy CPU: int8, greedy, VAD, and threads matched to free cores

**Seen in:** crm-saas evaluation of a client meeting recording (once)

**What happened:** Two meetings (~68 and 20 min, Hindi-English). No GPU, load average 10–15. A
1-minute test with 12 threads was still running after 9 minutes.

**What's beneath:** CPU inference is compute-bound; more threads than free cores thrash. Beam
search and conditioning on previous text multiply cost; silence wastes it.

**Fix:** Extract mono 16 kHz WAV; `WhisperModel("small", compute_type="int8", cpu_threads=6)` with
`vad_filter=True, beam_size=1, condition_on_previous_text=False, task="translate"`; run in the
background with `nohup`. For screens, grab a frame every 45 s and drop near-duplicates with an image
difference threshold. Report that the audio translation was rough with gaps and the screens were the
reliable source. Copy outputs out of the scratchpad to a durable folder.

**Rule:** Check `uptime` first, benchmark a 60 s slice, and state confidence per source.

#### When a slow step is questioned, explain its purpose and cost, and check where reference material comes from

**Seen in:** story-channel (once)

**What happened:** "Why do you need Whisper model?" while transcribing 17 reference videos with
`large-v3` (4–6 minutes each).

**Fix:** Explain: captions show only 2–3 words at a time; local Whisper is free and uploads nothing;
offer a model about 5× faster. The transcripts showed the audio was real comedians' club recordings
with a stick figure lip-synced on top, so only the format and tone were borrowed, and 10 original
sets were written. The remaining transcription was stopped when it was no longer needed.

**Rule:** Before copying a reference's tone, find out who wrote it; if it is someone else's material, take the format only.

### Script accuracy

#### Every number in narration has a check against the recording, written first

**Seen in:** course-videos, tutorial-channel (several times)

**What happened:** Narration said `report.sh` is 23 lines (it is 22); that `man -f passwd` shows
two pages (the recording listed three); that Fedora's folder layout is "the same" (it had one extra
folder); "about one hundred twenty milliseconds" after a re-measure gave 206.6 ms; "the shop is
open" when the recording ran at 21:26 and printed `open: false`; "all owned by root" for eight
programs when `ls -l` ran on two.

**What's beneath:** The script writer's memory and the recording diverge, and re-recording changes
volatile values (PIDs, image ids, a lynis score 67 → 68). Hard-typed numbers go stale silently.

**Fix:** Assertions in the script (`len(lines) == 22`, "exactly three pages listed") that stay as
guards. Generate volatile values and time-dependent lines from the recorded data (`OPEN`, the same
`data.js` the visuals read). Add speakable helpers (`ver("1.26.2")` → "one point twenty six point
two"). Mark missing recordings `PENDING` and refuse to voice them. Trim claims to what the commands
prove.

**Rule:** When a check fails, assume the narration is wrong until the recording says otherwise.

#### Fix narration before voicing; after voicing, weigh each fix against its cost

**Seen in:** course-videos (several times)

**What happened:** Review agents flagged "the Dockerfile is four lines" (a comment plus four
instructions), a quote credited to Docker that came from the kernel's overlayfs docs, an approximate
seccomp figure stated as fact, and a line that gave the answer before the learner's "guess".

**Fix:** Fix all before voicing: "a comment and four instructions", "Roughly, ...", correct
attribution, question → learner's real wrong guess → answer. Then update picture-side checks and
`T.word` anchors on changed text. For an already-voiced video, minor caption nits were left and reported.

**Rule:** Run accuracy reviews before TTS; let scene builders review the script they animate.

#### Remove claims you cannot back, and lint the script for style and pronunciation

**Seen in:** tutorial-channel (several times)

**What happened:** A rewritten C# script said managed thread ids two and three "went to" runtime
threads, which had not been verified.

**Fix:** Remove the claim. Run `lint-script.py` (filler openers, bare "Next", one-word sentences, a
pronunciation preview such as "ids -> eye-Dees"). Flag that the script was 32 minutes, under the
user's 40-minute minimum.

**Rule:** Every factual sentence traces to a captured output file.

#### Factual explainers: source every claim, hedge in the script itself, and label models as models

**Seen in:** story-channel, course-videos (recurring)

**What happened:** Science "why?" Shorts (why years feel shorter, why your recorded voice sounds odd,
the hypnic jerk).

**Fix:** WebSearch each claim before writing; sources go in the scene file header and a facts table
in `publish.md`. Hedge in the dialogue ("Janet said this", not "it's proven"). Show computed figures
as the model's arithmetic and illustrative ratings as illustrations. Say when studies were cited
from a summary and not read. Add "not medical advice". End with a "Not done" list and "Your call"
items, such as a series name the model invented.

**Rule:** Keep a claim / source / hedge table for factual content; flag every unverified line and invented label.

#### Thumbnails and on-screen labels follow the same accuracy rules as narration

**Seen in:** course-videos (several times)

**What happened:** A Diffie-Hellman thumbnail showed "orange + green = brown". Others said "2
transistors wide" where narration said "roughly two", "1 BILLION TONNES" where narration said "over a
billion", and "40 more minutes" before the length was measured. A terminal snippet's "Killed" line
was not what was recorded.

**What's beneath:** In the paint analogy, each side mixes its own secret into the *other side's*
public mixture, and both reach the same final colour without the secrets ever being combined in
public. "A + B = C" teaches the wrong model. Simplified art drifts away from hedged narration.

**Fix:** Redraw as two arrows into the same final colour; add "~" and "+" to match hedges; draw
recorded commands verbatim (only verbatim prefixes of output); replace unmeasured promises.

**Rule:** Re-read every thumbnail and label against the hedged script and the recordings.

#### Make thumbnails legible at grid size, and make text replacements assert their match count

**Seen in:** tutorial-channel (several times)

**What happened:** Viral-style thumbnails matching a sample from an earlier course. The first
message lacked the attachment. One crop fix silently did nothing because it targeted the wrong path.

**Fix:** Ask for the missing file rather than guess. Extract the sample's style; build `thumb.html`
with real captured data and open-licensed fonts; `thumb.mjs --check` renders a 168 px version ("if
you cannot read this, it is not done"). Replacements use `re.subn` with `assert n == 1`.

**Rule:** Test thumbnails at the size viewers see them; no-op edits must fail loudly.

### Publishing on YouTube

#### Check platform rules before choosing a format, and remove the abandoned plan when the goal changes

**Seen in:** story-channel (once), tutorial-channel (once)

**What happened:** "A 3-minute vertical video that works as both a long video and a Short?" Then
"just one video of 3.5 minutes (for watch time, shorts are not considered)". The user could not find
the `.srt` in the upload picker and asked how to make chapters.

**What's beneath:** At the time it was checked, a vertical video of 3:00 or less counted as a Short,
and only longer videos counted toward monetisation watch time. Long-form needs a custom 16:9
thumbnail. Subtitles go through their own flow (Add subtitles → Upload file → With timing).
Description chapters need the first at 0:00, at least three, each at least 10 s. "PG-13" was the
channel's own content rule, not a YouTube setting; the platform levers are "made for kids" and age
restriction.

**Fix:** Web-search the current rule. When the requirement changed, stop the background render,
delete the cut-short tool and its AGENTS.md section, and pad the story to 3:29 with new beats. Report
that the voiced length (3:12) came in under the draft.

**Rule:** Platform rules are looked up, not remembered; leave a margin over format thresholds.

#### Answer policy, pricing and limit questions from the current source page, quoted

**Seen in:** course-videos (once)

**What happened:** "I post only 2 to 3 shorts per day, is that an issue?"

**What's beneath:** YouTube's policy (renamed from "repetitious" to "inauthentic content" in 2025)
does not limit upload frequency. It targets content that "feels interchangeable from video to video"
and mass-produced templated AI content. Recurring characters are fine if each video has a distinct concept.

**Fix:** Fetch and quote the help page, then map it to the channel: varied substance, but surface
sameness (every title ending in "actually") was a risk. A variety rule and a pre-script variety
check went into the instruction files.

**Rule:** For policy, fetch and quote before advising.

#### Derived content takes the idea, never the assets

**Seen in:** story-channel, course-videos (recurring)

**What happened:** "Create a stick figure video on this <Short URL>". "Create GTA 6 shorts and add
our stick figure to avoid banning." A Short based on an internet meme.

**What's beneath:** Overlaying your own figure on someone's footage does not bypass Content ID or
the reused-content rule. Real brand interfaces, characters, logos, fonts and music are the assets
that get claimed.

**Fix:** Pull only subtitles and description (`yt-dlp --skip-download`), keep only the tip, write an
original story around the channel's cast, and draw a made-up studio UI instead of YouTube's. For the
game: commentary or news in fully original animation, with current facts searched first and
third-party estimates labelled. For the meme: use only the word. Save new content allowances the user
grants to project memory.

**Rule:** Correct a risky premise up front and offer the safe version.

#### Do not depend on scraping YouTube transcripts

**Seen in:** course-videos (several times)

**What happened:** `HTTP Error 429: Too Many Requests` on subtitles, `No supported JavaScript runtime
could be found`, `Requested format is not available`.

**What's beneath:** YouTube rate-limits subtitle fetches and now needs JS challenge solving; yt-dlp
expects a JS runtime such as deno.

**Fix:** `--ignore-no-formats-error --skip-download` for metadata, oEmbed and `--print description`
for summaries, and official docs or blog posts for the content.

**Rule:** Plan for primary written sources; treat transcripts as a bonus.

#### A variation must fill the source's gaps; record rejected ideas

**Seen in:** course-videos, browser-tools (twice)

**What happened:** A variation of a 72-minute React beginner course; "what more tools can we add",
with a reference tool's tool list as reference.

**Fix:** For the course: frame sheets (`fps=1/45,scale=384:-1,tile=6x4`) plus a transcript, then
list what it skips (data fetching and stale-response races, StrictMode, React 19 Actions and
`useOptimistic`, persistence), and ask scope as a multiple-choice question. For tools: diff the
reference tool list against the catalogue, filter by the product's thesis (on-device, privacy), check
slug clashes, sort order (`LC_ALL=C sort ... | diff -q`) and column counts, and record the skip list
in the plan and memory.

**Rule:** Rank ideas against your differentiator, and write down what you rejected so it is not reopened.

#### Publish metadata states only what the video contains, fits the limit, and has an English twin

**Seen in:** story-channel, course-videos (several times)

**What happened:** Twenty voiced chapter times pushed `publish.md` to 5,575 characters (limit
5,000). A claim about a vaccination window appeared in the description but never in the film. The
user asked for English versions of Hindi publish files and thumbnails.

**Fix:** Trim to 4,949; while trimming, a stale "Next: containers, with no Docker" was found and
fixed. Drop claims the video does not make, re-check facts on the day. Move full source lists to a
linked `SOURCES.md`. Add an "English version" section (title, description, English chapter names on
the same times) and `-en` thumbnails, and write the rule into the agent docs.

**Rule:** Re-run length checks after filling voiced times; when the user states a general rule, encode it in the project's agent docs.

### The companion website: SEO for a prerendered SPA

#### Whatever users see in the SPA must also be in the prerendered HTML; audit every built page

**Seen in:** browser-tools (once)

**What happened:** A new header tagline existed only in the client-rendered header. The home page
lacked Organization/publisher structured data.

**What's beneath:** Crawlers and answer engines read the prerendered HTML; many do not run
JavaScript. A sample of pages hides site-wide gaps.

**Fix:** A Python audit over all 1,129 `dist/**/*.html` pages: missing or duplicate titles,
descriptions and canonicals, exactly one `h1`, `lang`, `og:image`, structured data, stray `noindex`,
sitemap and `llms.txt` coverage. Add the tagline to the prerender in 12 locales. Write a failing test
first ("says who publishes the site"), then the Organization schema. Screenshot the header in the
longest locale (French) and widen it until it fits.

**Rule:** Audit built artifacts programmatically; check UI copy in the longest locale.

#### Freshness metadata must come from real change history, and builds without history must not invent it

**Seen in:** browser-tools, vector-editor (twice)

**What happened:** All 1,129 sitemap URLs had `<lastmod>` = build day. In vector-editor, `publish-oss.sh
--verify` printed new `fatal: not a git repository` lines; the live sitemap showed all 42 dates identical.

**What's beneath:** A build-date lastmod tells crawlers everything changed on every deploy, so they
learn to ignore it. A `git log` per file fails in a `git archive` extraction (no `.git`) and falls
back to "today". Worse, the production host built the OSS *mirror*, whose history is one squashed
commit per release touching every file. Separately, `typecheck && build` with a failing typecheck
skipped the build, so the first check read a stale sitemap.

**Fix:** A pure, tested `lastmod` function fed by one `git log --format=@%cs --name-only` walk
(newest first, first sighting wins), mapping each route to its source files; hubs take their newest
tool's date. Compute it where real history exists, ship it as a JSON file into the published tree,
and prefer it over git, then today. In a shallow clone, omit dates rather than lie. A test asserts
the symptom: dates must not all be equal (result: 15 distinct dates across 42 URLs).

**Rule:** Any build step that reads git history is wrong in shallow, squashed or archived builds;
freeze it at publish time. Do not wave through new stderr noise.

#### Enforce SEO length limits as a test over every page and locale, then split the rewrite by file ownership

**Seen in:** browser-tools (several times)

**What happened:** "Fix all" for 142 long English titles and 99 long descriptions. The model
extended "all" to every locale: 707 heads, with Japanese counted at double width and a 70-character
minimum for descriptions.

**Fix:** `seo-lengths.test.ts` runs `metaFor` over all paths × shipped locales; a dump groups
offenders by source file. Six agents each owned an explicit file set, with no git changes or builds.
Afterwards: the full suite, a diff scan for house-rule violations (no em or en dashes), a rebuild,
the site audit, and a random read of rewrites. A French "Les 1 fonctionnent" on a one-tool hub led
to a test across locales and a singular template.

**Rule:** Make constraints executable across the whole output space; count-based templates need a
singular form in every language.

**Working with the LLM:** A user's "all" usually means the whole class of problem. Check other
locales and surfaces, and say how you scoped it.

#### Redirect duplicate names to the canonical page after checking it really covers the feature

**Seen in:** browser-tools (once)

**What happened:** 18 to-do rows were existing tools under other names (`unix-timestamp`,
`pdf-to-jpg`...).

**Fix:** Check real capability first (PDF to Images does JPG and PNG, not WebP, so `pdf-to-webp`
stayed a to-do). Check alias slugs do not collide; build and confirm every redirect in
`dist/_redirects`; one commit per target tool.

**Rule:** Duplicates compete in search; alias them, but only where the feature truly exists.

#### Sponsor slots: reserved height, `rel="sponsored"`, consent-gated tracking, and a hash that actually spreads

**Seen in:** browser-tools (once)

**What happened:** A test of "spread across sponsors" failed: with a `*31` string hash, almost every
page landed on the same one of two sponsors.

**What's beneath:** A simple multiplicative string hash taken modulo a small number can depend
mostly on low bits that vary little between similar strings (page paths sharing a prefix and
suffix). FNV-1a mixes every byte into all bits, so its low bits spread.

**Fix:** One data module rendered by live components and the prerender; https-only validity filter
with a "Sponsor this spot" fallback; UTM tags that never override the sponsor's own; `rel="sponsored"`;
`min-h` reserved so filling the slot causes no layout shift; click tracking only through `window.gtag`,
which exists only where the consent gate loaded analytics. Placement was asked, not assumed.

**Rule:** Test the distribution of any hash-based rotation; reuse the existing consent gate for tracking.

## Checklist

- Probe every final file with ffprobe (streams, duration) and a full `-f null` decode.
- Compare audio and video stream durations, and the last caption cue with the file length.
- Measure integrated loudness and true peak with `ebur128` against the channel target.
- Count caption cues against narration lines.
- Review a contact sheet of stills, then frames decoded from the final MP4.
- Keep written and spoken text separate; scan captions for respellings and scripts for uncovered identifiers.
- After any narration edit, grep `T.word(` anchors and run the scene modules' load-time checks.
- Proofread and fact-check the whole script, and run the dry-run cost estimate, before paid TTS.
- After every voicing run: duration-ratio check, then transcript diff, then a larger model, then re-voice.
- Keep TTS tags short and delivery-only, and fix them in the generator.
- Check hook timing after voicing; ellipses and counts stretch.
- Decide speed and voice on one calibration video before the batch.
- Confirm a setting reaches the outgoing TTS request and the cache key.
- Join with `-c copy` only after confirming identical stream parameters; conform new clips instead.
- Offset captions and chapters by measured ffprobe durations; check the end of long joins.
- Use absolute paths in concat lists and `mkdir -p` output folders.
- Format floats before putting them into ffmpeg arguments.
- Never run two jobs that write the same `build/` folder; after stopping, look for orphaned ffmpeg.
- Decode audio for Whisper with ffmpeg into float32 samples.
- Generate narration numbers from the recording or data file, with a check in the script.
- Check thumbnails against the hedged script and at grid size.
- Look up platform rules and policy pages on the day, and quote them.
- Take ideas from references, never their assets or brand interfaces.
- Keep `publish.md` under 5,000 characters, with only claims the video makes, plus an English version.
- End every report with verified facts, unverified items and known inconsistencies.

## Rules for CLAUDE.md

```
- A video is not done until you have checked: ffprobe streams and duration, a full decode, audio vs video duration, ebur128 loudness and true peak, caption cue count, and a contact sheet of frames decoded from the final MP4.
- You cannot hear or watch output. In every completion report, list what you verified (with numbers) and what a human must still check (pronunciation, real playback). Never write "verified" for something you only inferred.
- Narration lines are authored in written form. Spoken forms come from the pronunciation table. Captions must never contain respellings.
- Narration is an API for scenes: after any script edit, grep T.word anchors on changed lines and import every chapter module to run its checks before rendering.
- Before any paid TTS run: proofread and fact-check the whole script, check the cache will be reused where nothing changed, and run the dry-run cost estimate. Do not change speed or voice without stating that it re-bills everything.
- After every voicing run, flag clips by duration ratio, transcribe flagged clips, confirm with a larger model, and only then re-voice. Fix tags in the script generator, not only in generated files.
- Keep TTS delivery tags short and delivery-only; never describe the scene inside a tag.
- Do not introduce a cheaper draft voice or other intermediate step the user did not ask for.
- Join videos with stream copy only after confirming identical stream parameters; re-encode only the new clip to match. Offset captions and chapters by measured ffprobe durations, never planned ones.
- Never run two jobs that write the same build folder. When stopping a pipeline, check for and kill orphaned ffmpeg children, and stop your own background watchers when done.
- Every number in narration, thumbnails and publish text must trace to a recording, a data file or a cited source; generate volatile values from recordings.
- Look up platform rules and policies on the day and quote the source. Never reuse another creator's footage, characters, music or real brand UI.
- When the user states a general preference, write it into the project's agent docs and memory.
```
