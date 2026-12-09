# Category: job and studentship adverts

A PhD studentship or job advert filled into an institution's template and posted on a jobs board.

1. **Profile.** The task root's `.academia/profile.tsv` names the genre and the author's preset:
   `genre phd-advert` and `preset <id>`. What an advert must say (template text verbatim, guidance
   answered, funding itemised, quantified motivation, ...) is the genre's rules:
   `academia write resolve --task write --scope summary`.
2. **Word limit.** jobs.ac.uk takes an advert of under 500 words, counted as a reader sees it:
   `academia docx words <advert.md> --limit 499`. Raise the limit only when the user rules so.
3. **Iterate in versions.** Each round of the Markdown is a new `review/<advert>-V0.N.md` beside the
   previous ones; never overwrite a version the user may be reviewing (hard rule 9).
