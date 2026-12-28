from collections import Counter


def word_count(text):
    return len(text.split())


def most_common(text, n=3):
    return Counter(text.lower().split()).most_common(n)
