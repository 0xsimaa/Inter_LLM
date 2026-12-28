def format_row(item):
    return f"{item.sku:<8} {item.name:<20} {item.price:>8.2f} x{item.qty}"


def render(store):
    lines = [format_row(i) for i in store.items.values()]
    return "\n".join(lines)
