#!/usr/bin/env python3
"""Render the digest prompt (t1260).

What the digest collects and which sections it writes used to be written into
`status/digest-prompt.md` by hand, so muting a source — an outage or air-raid section
reporting a place the alerts do not apply to — meant editing a committed prompt and
remembering to revert it. Both lists are now `digest.probes` and `digest.sections` in the
config, overridable in `config.local.json` like the watcher's list (t1259).

An empty or malformed list falls back to the default: a digest with no probes collects
nothing and would report an empty day as if it were a quiet one.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from noosconf import conf, path   # noqa: E402

DEFAULT_PROBES = ["loe", "alarm", "weather", "host", "services", "tasks", "cal"]
DEFAULT_SECTIONS = ["Світло", "Тривоги", "Погода", "Сервер", "Пошта", "Календар",
                    "Задачі", "Соцмережі", "Новини"]


def resolve(configured, default):
    """A list of non-blank names, or the default when the value is missing or malformed."""
    if isinstance(configured, list):
        names = [str(x).strip() for x in configured if str(x).strip()]
        if names:
            return names
    return list(default)


def render(template, part, probes, sections):
    """Substitute the part of the day, the probe list and the section list."""
    return (template
            .replace("{{ЧАСТИНА}}", part)
            .replace("{{СТАТУС}}", " ".join(resolve(probes, DEFAULT_PROBES)))
            .replace("{{РОЗДІЛИ}}", " / ".join(resolve(sections, DEFAULT_SECTIONS))))


def main():
    part = sys.argv[1] if len(sys.argv) > 1 else "вечірній"
    template = (path("paths.home") / "status" / "digest-prompt.md").read_text(encoding="utf-8")
    sys.stdout.write(render(template, part,
                            conf("digest.probes", None), conf("digest.sections", None)))


if __name__ == "__main__":
    main()
