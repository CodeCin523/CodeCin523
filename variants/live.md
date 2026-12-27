<!-- ------------------------------------------------------------------
     VARIANT: live. One rule, held strictly.

       Every number, date and repository name on this page lives in an
       SVG and is regenerated hourly. Every sentence is hand written
       and does not move.

     So the markdown never changes, and the hourly commit only ever
     touches files in cards/. No lineage tree here: this page is about
     now, not about how it got here.
     ------------------------------------------------------------------ -->

# {{name}}

**{{tagline}}**

{{blurb}}

It often starts with me asking what I would get if I went one level lower. I
build the answer, then try to carry it back up. Sometimes that pays for
itself, sometimes the trip costs more than it returns and I take the loss.
Wanting to know how Unity worked is why I now maintain a plugin ABI in Zig.

<p align="center">
  <img src="cards/overview.svg" alt="Overview">
  <img src="cards/languages.svg" alt="Languages by bytes written">
</p>

## Where the time actually goes

Ranked by commits over the last year rather than by stars, because stars
measure whether anyone noticed and commits measure what I did. Private
repositories are counted but deliberately not named: the proportions stay
honest without putting unfinished or commercial work on display.

<p align="center">
  <img src="cards/activity.svg" alt="Commits over the last year" width="860">
</p>

---

<sub>Nothing on this page is typed by hand except the words. The cards are
rebuilt every hour by <a href="scripts/build_cards.py">a script</a> and
<a href=".github/workflows/build-readme.yml">a workflow</a>.
Last run {{generated_at}}</sub>
