<!-- ------------------------------------------------------------------
     VARIANT: live. Two rules, held strictly.

       Every number, date and repository name on this page lives in an
       SVG. Every sentence is hand written and does not move.

       Nothing rendered here may be finer grained than a day, and the
       timeline no finer than a week. A figure that ticks every hour is a
       commit every hour, and the page would look identical either way.

     So the only line of markdown that ever changes is the stamp at the
     bottom, and it only changes on a run that found something new. No
     lineage tree here: this page is about now, not about how it got here.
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

<sub>Nothing on this page is typed by hand except the words. A
<a href="scripts/build_cards.py">script</a> and a
<a href=".github/workflows/build-readme.yml">workflow</a> re-read the numbers
on an hourly schedule, or GitHub's idea of one, and rebuild the cards only
when something has actually moved.
Last rebuilt {{generated_at}}</sub>
