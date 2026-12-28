def find_by_author(books, author):
    return [b for b in books if b.author == author]


def find_by_title(books, text):
    return [b for b in books if text in b.title]
