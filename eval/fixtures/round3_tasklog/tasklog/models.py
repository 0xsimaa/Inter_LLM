from dataclasses import dataclass


@dataclass
class Task:
    id: int
    title: str
    minutes: int = 0
    done: bool = False

    def is_open(self):
        return not self.done

    def log(self, minutes):
        self.minutes += minutes
