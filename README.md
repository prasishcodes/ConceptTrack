# ConceptTrack

A Django-based concept-level learning assessment and early-intervention analytics platform for undergraduate programming courses.

## Run it

```bash
python3 -m venv venv
venv/bin/pip install -r requirements.txt
venv/bin/python manage.py migrate
venv/bin/python manage.py seed_cs101
venv/bin/python manage.py runserver
```

Open http://localhost:8000. MAMP is not needed, Django has its own server and uses SQLite.

`seed_cs101` creates the CS101 course and simulated results, and prints the demo sign-ins. It can be run again safely and refuses to run with `DJANGO_DEBUG=0`. Create an administrator with `venv/bin/python manage.py createsuperuser`.

Run the tests with `venv/bin/python manage.py test`.

## Settings

All optional, read from the environment.

| Variable | Purpose |
| --- | --- |
| `ANTHROPIC_API_KEY` | Switches the AI study assistant on. Stays on the server |
| `ASSISTANT_MODEL` | Model the assistant uses, default `claude-haiku-5-5` |
| `GUARDIAN_PORTAL` | `0` turns the guardian portal off |
| `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS` | Set all three before hosting this anywhere public |

Times are shown in Asia/Kathmandu (`TIME_ZONE` in `config/settings.py`). Charts and fonts load from a CDN. Offline, every chart's figures are still in the table on the same page.

## Where things are

| File | Contents |
| --- | --- |
| `courses/analytics.py` | Scoring, Confusion Index, misconceptions, difficulty, before/after, effects report |
| `courses/access.py` | Which role may see which subject |
| `courses/assistant.py` | AI study assistant and the quiz and exam lock |
| `courses/views.py`, `views_student.py`, `views_teacher.py` | Pages, shared and per role |
| `courses/forms.py` | Forms and their validation |
| `courses/management/commands/` | CS101 content and simulated data |

## How the scoring works

The constants are at the top of `courses/analytics.py`.

- **Concept score**: correct answers ÷ questions asked on that concept, in one sitting. Every sitting stores a time-stamped score.
- **Confusion Index**, 0 to 100, from each student's last 6 answers per concept:
  `100 × (0.60 × error rate + 0.25 × share of students struggling + 0.15 × share of students flagging)`
  - The error rate is pulled towards 50% while there are few answers: `(wrong + 2.5) / (answers + 5)`.
  - A student with one wrong answer counts half, with repeated errors in full.
- **Bands** use `100 − index`: 0 to 40 high confusion, 41 to 60 moderate, 61 to 100 low. Student progress bars use the same bands on the score.
- **Misconceptions** are flagged for a student when picked twice in their last 6 answers, and class-wide when at least 2 students and 25% of those answering picked it.
- **Difficulty** starts at Easy, rises one level after 3 correct answers in a row at the current level, and steps back when a recurring misconception is chosen again. Exams never move it.
- **Before/after** compares a student's last score before the intervention with their follow-up quiz. Students without an earlier score are left out.

The weights and thresholds are starting values chosen by judgement. They still need checking against trial data, as Iteration 5 of the proposal plans.

## Simulated data

Demo accounts carry an `is_simulated` flag. Their names show "(simulated)" and the effects report says how many are included. Their results are generated with a built-in improvement after each intervention, so they demonstrate the report and are not evidence that interventions work.
