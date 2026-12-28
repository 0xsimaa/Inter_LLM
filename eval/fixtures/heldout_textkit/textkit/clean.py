import re


def strip_extra_spaces(text):
    return re.sub(r"[ \t]+", " ", text).strip()


def to_snake(text):
    return re.sub(r"[\s-]+", "_", text.strip()).lower()
