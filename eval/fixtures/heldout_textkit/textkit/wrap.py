import textwrap


def wrap_text(text, width=40):
    return "\n".join(textwrap.wrap(text, width))
