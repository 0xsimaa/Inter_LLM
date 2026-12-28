def to_hours(minutes):
    return minutes / 60


def format_duration(minutes):
    hours, rest = divmod(minutes, 60)
    return f"{hours}h{rest:02d}m"
