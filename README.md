# Shiftswap

A web app for teams that work 12-hour day and night shifts. People put shifts they can't work on a swap board, colleagues pick them up, and a team lead approves. Before anything is saved, the app checks working-time rules for both people.

![Team rota with day and night shifts for four crews](docs/screenshots/rota.png)

## Why I made it

I work 12-hour day and night shifts myself. Swapping a shift is normal in this kind of job. The dangerous part is the rest time, because nobody checks it. Take a colleague's day shift right after your own night shift and you go from 12 hours of night work straight into 12 hours of day work.

I wanted a tool where that can't happen by accident. If a swap breaks a rule, the app tells you which rule and why, before anyone says yes.

## What it does

- Shows the team rota for two weeks, with a cover row at the bottom that turns red on days when nobody is planned.
- Builds the rota from a pattern. Write `DDNN----` once (two days, two nights, four off) and it fills in weeks of shifts for every crew.
- Has a swap board. Offer a shift with a short note, or take one and give one of your own shifts back.
- Checks the rules when someone takes a shift and again right before the lead approves it:
  - minimum rest between shifts (11 hours by default)
  - maximum days in a row
  - maximum hours in any 7 days
- Only new problems block a swap. If someone's schedule was already over a limit, an unrelated swap doesn't get stuck because of it.
- Lets the lead approve or reject with a reason. Teams that don't want approvals can switch them off.
- Gives every person a private calendar feed (.ics), so shifts show up in Google Calendar, Outlook or on the phone and update after every swap.
- Works on a phone, which matters because nobody opens a laptop to swap a shift.

## Screenshots

| | |
|---|---|
| ![Dashboard with next shifts](docs/screenshots/dashboard.png) | ![Swap board](docs/screenshots/board.png) |
| My shifts, hours this month and the calendar link | The swap board with notes from colleagues |
| ![Warning about rest time](docs/screenshots/take-blocked.png) | ![Lead approval screen](docs/screenshots/approvals.png) |
| Taking this night shift would leave 0 hours of rest | The lead sees the rules check for both people |

<img src="docs/screenshots/mobile.png" alt="Dashboard on a phone" width="260">

### Design

The look comes from the signage manual Massimo Vignelli and Bob Noorda made for the New York subway in 1970: black bands with a thin white stripe along the top, one plain typeface, and round coloured bullets that name each line. Here every shift type is a bullet in a subway line colour, and a shift that's been offered for swap becomes a diamond, the shape the subway uses for express trains. In the team rota each person's row is a line on a strip map and their shifts are the stops, so gaps and long runs of nights show up at a glance. Your own row is drawn heavier, like the "you are here" line on a station map. The typeface is Barlow, served with the app under the SIL Open Font License.

## How the rules check works

The rules live in [`rota/rules.py`](rota/rules.py). They are plain functions that take a list of time intervals and return a list of problems. They don't touch the database, so they are quick to test and the app can use them for "what if" questions.

When someone wants to take a shift, the app:

1. loads the shifts of both people for ten days around the swap,
2. builds their schedules as they are now and as they would be after the swap,
3. runs the checks on both versions and keeps only the problems that are new.

One detail worth knowing: a night shift from 18:00 to 06:00 on the last Saturday of October is 13 hours long, because the clocks go back. Python subtracts two times in the same time zone by the wall clock, so it says 12. The rules convert to UTC first. There is a test for the October night and one for the March night, which is only 11 hours.

## Run it locally

You need Python 3.12 or newer.

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # macOS / Linux
pip install -r requirements-dev.txt
python manage.py migrate
python manage.py seed_demo
python manage.py runserver
```

Open http://127.0.0.1:8000 and log in. The demo team has eight people in four crews and ten weeks of shifts.

| User | Password | Role |
|---|---|---|
| `lead` | `demo1234` | team lead, approves swaps, builds the rota, can open `/admin` |
| `martin`, `jana`, `peter`, `lucia`, `tomas`, `katka`, `michal` | `demo1234` | workers |

`python manage.py seed_demo --reset` starts the demo over.

## Run with Docker

```bash
cp .env.example .env    # then set DJANGO_SECRET_KEY to something long and random
docker compose up --build
```

This starts PostgreSQL and the app behind gunicorn on http://localhost:8000. Migrations run on start, and the demo data is loaded when `SEED_DEMO=1`.

## Tests

```bash
pytest
```

64 tests cover the rules (including the clock changes), the rota patterns, the whole swap workflow, permissions, the calendar feed and the main pages. GitHub Actions runs them against SQLite and PostgreSQL, checks formatting with ruff, checks for missing migrations and builds the Docker image.

## Project layout

```
config/            settings and URLs
rota/
  rules.py         working-time rules, no database
  patterns.py      rotation patterns like DDNN----
  services.py      swap workflow and rota generation
  ical.py          calendar feed writer
  views.py         thin views that call services
  templates/       server-rendered pages, no JavaScript needed
tests/             pytest suite
```

## Security notes

- No inline scripts or styles, so the Content Security Policy can stay strict (`script-src 'self'`).
- Every state change is a POST with a CSRF token.
- People only see their own team. Requests from another team return 404.
- Calendar links use a random 32-character token. Anyone with the link can read the shifts, which is how calendar subscriptions work, so the page says to keep it private.

## Limits and ideas for later

- There are no notifications yet. An email or push message when someone takes your shift would be the next thing to add.
- One person belongs to one team.
- The rules are simplified. Real labour law has more cases, for example averaging hours over several months.
- There is no sign-up page. The lead adds people in the Django admin.

## How it was built

Built with an AI coding agent (Claude Code). The idea and the rules come from my own work on 12-hour shifts.

## License

[MIT](LICENSE)
