# Board tab: design

Date: 2026-12-26. Status: approved by the user. Extends the [WebStatus design](2026-12-26-web-status-design.md).

**[user]** marks the user's decisions, **[proposed]** the author's calls.

## Intent

A second view of the same sessions, like a Jira board: at a glance, what stage each session is at, which project it belongs to
and which session it waits for.

## Goals

- Two tabs: Board and Table (the earlier page, unchanged). The page always opens with Board. **[user]**
- Four columns: In progress, Pending, Waiting, Done. **[user]**

  | Column | Sessions |
  |---|---|
  | In progress | `working` |
  | Pending | `pending`: waits for another session |
  | Waiting | `waiting`: waits for the user |
  | Done | `done` and closed |

- A card shows the session name, the percentage at the top right and the approximate finish time at the bottom right. **[user]**
- The card color means the project; the legend is at the top left. **[user]**
- An arrow goes from a pending card to the card it waits for. **[user]**

## Details **[proposed]**

- A session closed before its task was done is pale and says "closed, was working".
- Only In progress cards have a finish time, as in the table. When it has passed, it is red.
- If the awaited session is not on the board, the card says "Waits for: NAME" instead of having an arrow.
- If several sessions have the awaited name, an arrow goes to each. A session never points to itself.
- An In progress card with a question has a blinking red frame **[user]** and says "question for you".
- Task, note and the text of the question stay in the table only.
- The order of cards within a column is the order of the table.
- On a phone the columns form two rows: Waiting and Done, below them In progress and Pending. **[user]** The board never
  scrolls sideways. In progress and Pending stay side by side, so that most arrows are short. The same layout is used in
  every window that is too narrow for four columns.
- Arrows run behind the cards and are redrawn when the data or the window size changes.
- A project gets the first free color of a fixed palette and keeps it in that browser. Another device may show other colors.
  With more projects than colors, colors repeat.
- Text stays readable on every card color in the light and the dark theme.

## Non-goals

Moving cards by hand, filters, changing anything from the page.

## Approaches

1. **Extend `page.html`, arrows as an SVG layer. Chosen.** One request serves both views; no packages.
2. A separate page for the board. It would duplicate the refresh, time and error code, and switching would reload the page.
3. A ready board or diagram library. It breaks the rule "no packages" and would have to be stored in the repository.

## Changes

- `view.py`: each session gets `awaits`, the ids of the sessions it waits for. The rule that compares names stays in one
  place, in Python.
- `page.html`: tabs, legend, board, arrows.
- `README.md` and the main design: the new tab.

## Checks

- Unit tests for `awaits`: found, not found, several with one name, itself, not pending.
- In a browser with sample data: every column, arrows also within one column and to a closed session, many projects, long
  names, phone width, dark theme, no sessions, no connection.
