def formatDuration(durationMs: float) -> str:
    totalMinutes = int(max(durationMs, 0) // 60000)
    days, remainingMinutes = divmod(totalMinutes, 1440)
    hours, minutes = divmod(remainingMinutes, 60)

    if days:
        return f"{days}d {hours}h {minutes}m"

    if hours:
        return f"{hours}h {minutes}m"

    return f"{minutes}m"
