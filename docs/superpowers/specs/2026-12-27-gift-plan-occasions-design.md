# Occasion and gift day of a gift plan

**Intent.** A gift plan had one date, the due date, and the occurrence of the event it was for was
guessed from it. A Christmas gift given on 28 December was not counted for that Christmas, a plan
without a date slid to the next year on 26 December, and "Given on" showed the day of the click.

**Goals.** Store which occurrence a plan is for (the *occasion*, "Christmas 2026") apart from the
day it is given (the *gift day*, 28 December).

**Non-goals.** Recording the celebrations themselves (who meets on which day); a buy-by date.

## Approaches

1. Keep one date and widen the tolerance around the event: little code, but the year stays a guess.
2. **Store the occasion and the gift day (chosen).** Nothing left to guess, one more field;
   existing plans must be converted.
3. Shared celebrations with their own date and guests: one place to change a date, but one more
   object to manage for an occasional need. Still possible on top of 2.

## The two dates

- `Relation.occasion_date`: one of the dates of a repeating event, the recipient's birthday for the
  Birthday event, the date of a one-time event. Empty without an event, for an unscheduled event,
  and for the Birthday event with a group or a person without a birthday.
- `Relation.gift_date` (was `due_date`): the day the gift is, or was, given. Defaults to the
  occasion, freely editable, optional without an occasion.
- Coverage, the event page and "Plan again" read the occasion. Reminders, lateness, calendar,
  sorting and history read the gift day.
- Label: "Christmas 2026" for yearly events and birthdays, the event name and full date for more
  frequent ones, the event name alone for one-time events.

## Rules on save

- The default occasion is the next one. When a gift day was given without an occasion, it is the
  occasion on that day; else the one at most 30 days before it (half a period at most); else the
  next one.
- An occasion that does not belong to the plan's event and recipient is computed again when the
  event, recipient or occasion changes. An unchanged past occasion is kept, even when the event
  has moved since.
- The gift day follows a new occasion when it was empty or equal to the previous one (and not
  chosen along with the new occasion), unless the plan is given or abandoned.
- When the date of an event or a birthday changes: a one-time event takes all its plans along;
  otherwise upcoming occasions move to the nearest new one and past ones stay. Live plans without
  an occasion get the next one. An event that loses its date clears the occasions, not the gift
  days.

## Screens

- Choosing an event fills the occasion (previous, next and following ones, plus the stored one) and
  the gift day. "Other date…" opens all the dates of the event: 12 years a page for yearly events
  and birthdays, the months of a year for monthly ones, the days of a month for weekly and daily
  ones. Without JavaScript, the date is typed in a field of its own, and a day that is not one of
  the event's is refused with the closest one. A one-time event shows no occasion field. A hint says how far the gift day is from
  the occasion and offers to go back to it.
- Date label, never a status change: to prepare, past day: "2 days late"; to give, past
  day: "Given?"; given: "Given on"; abandoned: the date without alert. "Given?" plans get their own
  "To confirm" section, apart from late plans, in the dashboard, the workspace and the email.
- An idea is no commitment: it stays in "Ideas" with its date, moves to "Due soon" in its last
  7 days, and goes back to "Ideas" afterwards, never late.
- Marking as given keeps the planned day, or uses today when it is empty or still to come. The
  reaction panel shows it, editable. Undo restores status and date. A given plan cannot have a
  future day.
- Duplicate and "Plan again" take the next occasion and its day.
- The advanced list gains the bulk actions "Change the gift day" and "Change the occasion".

## Converting existing plans

| Existing plan | Occasion |
| --- | --- |
| One-time event | Its date |
| With a due date | The rule used on save |
| No due date, live | First occasion after creation; when past: the last past one for "To give", the next one otherwise |
| No due date, given | The one nearest to the day of the status change |
| No due date, abandoned | First occasion after creation |

Live plans without a due date take the day of their occasion. Given plans follow the rule of a new
click. The migration prints the ids of doubtful plans. Due dates were not used as buy-by dates.

## Slices

1. Occasion and gift day: storage, conversion, forms, event page, reminders, "Plan again".
2. "Given on" and "Given?": editable given day, labels, "To confirm", conversion of given plans.
3. Bulk actions.
