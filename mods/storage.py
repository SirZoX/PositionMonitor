import json
import os


def loadJson(path: str, parse):
    """Returns parse(content), or None if the file does not exist yet."""
    if not os.path.exists(path):
        return None

    try:
        with open(path, "r", encoding="utf-8") as file:
            return parse(json.load(file))
    except Exception as exception:
        # Set the unreadable file aside so the next save does not overwrite it
        os.replace(path, f"{path}.bad")
        raise Exception(f"{path} is damaged, kept as {path}.bad ({exception})") from exception


def saveJson(path: str, data) -> None:
    # Written aside and swapped in, so an interrupted write never damages the stored data
    temporaryFile = f"{path}.tmp"

    with open(temporaryFile, "w", encoding="utf-8") as file:
        json.dump(data, file, indent=2)

    os.replace(temporaryFile, path)
