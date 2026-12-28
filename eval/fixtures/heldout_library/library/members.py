from dataclasses import dataclass


@dataclass
class Member:
    member_id: str
    name: str

    def greeting(self):
        return f"Hello, {self.name}"
