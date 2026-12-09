# Merge brief: add new lessons to an existing chapter

Input: `chapters_in/NN-name.md` (new raw entries since the last update) and the current `kb/NN-name.md`.
Output: an edited `kb/NN-name.md`. Do not rewrite the chapter. Keep its structure and voice
(see WRITE_BRIEF.md for the lesson format and the privacy rules).

For each new entry:

1. **Same lesson already there** (same mechanism, even if the symptom differs): do not add a
   lesson. Add the project to **Seen in**, raise the recurrence ("once" -> "twice" -> "several
   times" -> "many times, across projects"), and add a sentence to What happened or What's
   beneath only if the new case teaches something the lesson does not already say.
2. **Contradicts a lesson** (a newer tool version changed the behaviour, or the old fix was
   wrong): update the lesson, say what changed and since which version. Never leave two lessons
   that disagree.
3. **New lesson**: add it under the right section, in the full format. Skip it if it is a one-off
   with no mechanism worth teaching.
4. If a recurrence reaches "many times, across projects", check whether the rule belongs in
   `CLAUDE-rules.md` Part 1 or in `00-principles.md`, and say so in your report.

Report at the end: lessons added, lessons merged into (title), lessons changed, rules to promote.
