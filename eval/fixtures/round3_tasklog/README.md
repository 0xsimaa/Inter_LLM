# tasklog

A small task tracker with time logging.

## Usage

```
python -m tasklog.cli list
python -m tasklog.cli done ID
```

## Modules

* `tasklog/models.py` - the `Task` dataclass.
* `tasklog/store.py` - `TaskStore`, an in-memory collection of tasks.
* `tasklog/reports.py` - text summaries.
* `tasklog/timeutil.py` - helpers for minutes and durations.
