from .models import Task

MAX_TITLE = 80


class TaskStore:
    def __init__(self):
        self.tasks = {}
        self.next_id = 1

    def add(self, title):
        task = Task(self.next_id, title[:MAX_TITLE])
        self.tasks[task.id] = task
        self.next_id += 1
        return task

    def get(self, task_id):
        return self.tasks[task_id]

    def open_tasks(self):
        return [t for t in self.tasks.values() if t.is_open()]

    def finish(self, task_id):
        self.tasks[task_id].done = True
