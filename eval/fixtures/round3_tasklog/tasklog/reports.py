def summary_line(task):
    mark = "x" if task.done else " "
    return f"[{mark}] {task.id}: {task.title} ({task.minutes} min)"


def render(tasks):
    return "\n".join(summary_line(t) for t in tasks)
