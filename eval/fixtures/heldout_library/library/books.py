from dataclasses import dataclass


@dataclass
class Book:
    isbn: str
    title: str
    author: str
    copies: int = 1

    def short(self):
        return f"{self.title} by {self.author}"
