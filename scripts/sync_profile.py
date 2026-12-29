#!/usr/bin/env python3
"""Refresh managed README sections from one revision of the AIO TunerHub catalog."""
import argparse
import datetime as dt
import hashlib
import html
import json
import os
from pathlib import Path
import re
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = "OliOli2013/aio-iptv-projekt"
SITE = "https://aio-iptv-projekt.pages.dev/"
GALLERY = ("picon-updater", "simple-iptv-epg", "iptv-dream")
ORDER = ("aio-panel", *GALLERY, "myupdater", "pp-channel-sync", "neoradio",
         "aio-napisy-pl", "e2-doctor", "aiohd-next", "opencamview")
DATE_FMT = "%d.%m.%Y"
VERSION = re.compile(r"[0-9]+(?:\.[0-9]+){1,4}(?:-r[0-9]+)?")
FILES = ("data/projects.json", "data/aio-catalog-v1.json", "data/aio-release-sources-v1.json",
         "assets/js/aio-command-catalog.mjs")


def check(ok, message):
    if not ok:
        raise ValueError(message)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def github(path, raw=False):
    headers = {"Accept": "application/vnd.github.raw+json" if raw else "application/vnd.github+json",
               "User-Agent": "AIO-profile-sync"}
    if os.environ.get("GH_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GH_TOKEN"]
    request = urllib.request.Request(f"https://api.github.com/repos/{UPSTREAM}/{path}", headers=headers)
    opener = urllib.request.build_opener(NoRedirect)
    for attempt in range(3):
        try:
            with opener.open(request, timeout=18) as response:
                data = response.read(4_000_001)
                check(len(data) <= 4_000_000, "Odpowiedź GitHub jest zbyt duża")
                return data if raw else json.loads(data)
        except (urllib.error.URLError, TimeoutError) as exc:
            if attempt == 2 or getattr(exc, "code", 500) < 500:
                raise
            time.sleep(2 ** attempt)


def snapshot(local=None):
    if local:
        return lambda path: (local / path).read_bytes()
    revision = github("commits/main")["sha"]
    check(re.fullmatch(r"[a-f0-9]{40}", revision), "Nieprawidłowa rewizja")
    print("AIO TunerHub", revision)
    return lambda path: github(f"contents/{path}?ref={revision}", raw=True)


def plain(text):
    """Treat release notes as untrusted plain text, never as GitHub markup."""
    line = " ".join(text.split())
    line = re.sub(r"(?i)(?:\b[A-Za-z]+://|\bwww\.)\S+", "", line)
    line = re.sub(r"[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]", "", line).strip()
    check(line, "Pusty opis lub nazwa")
    if len(line) > 210:
        line = line[:206].rsplit(" ", 1)[0].rstrip(",.:") + "…"
    line = html.escape(line, quote=False)
    return re.sub(r"([\\|\[\]()*_`!@#~])", r"\\\1", line)


def version(value):
    check(isinstance(value, str) and VERSION.fullmatch(value), "Nieprawidłowa wersja pakietu")
    return value


def date(value):
    parsed = dt.datetime.strptime(value, DATE_FMT).date()
    check(value == parsed.strftime(DATE_FMT), "Nieprawidłowa data wydania")
    return parsed


def section(text, key, value):
    start, end = [f"<!-- aio:{key}:{kind} -->" for kind in ("start", "end")]
    check(text.count(start) == text.count(end) == 1, f"Usunięty lub powtórzony znacznik {key}")
    before, _, remaining = text.partition(start)
    body, sep, after = remaining.partition(end)
    check(sep and "<!-- aio:" not in body, f"Nieprawidłowe granice sekcji {key}")
    return before + start + "\n\n" + value + "\n\n" + end + after


def render(original, read):
    projects, catalog, sources = (json.loads(read(path)) for path in FILES[:3])
    raw = read(FILES[3]).decode("utf-8")
    # Only the JSON object is read. Do not execute code from the website repository.
    previews, _ = json.JSONDecoder().raw_decode(raw.split("const previews=Object.freeze(", 1)[1].lstrip())
    rows = {p["id"]: p for p in projects}
    generated = {p["id"]: p for p in catalog["projects"]}
    check(len(generated) == len(catalog["projects"]), "Powtórzony projekt w katalogu")
    check(len(rows) == len(projects) and set(ORDER) <= sources.keys(), "Niekompletny katalog AIO")
    check("aio-tvp-live" not in sources, "TVP Live ma osobną sekcję dostępu")
    briefs = json.loads((ROOT / "scripts/briefs.json").read_text())
    links, names = {}, {}
    table = []
    for key in [*sources, "aio-tvp-live"]:
        check(re.fullmatch(r"[a-z0-9-]+", key), "Nieprawidłowy identyfikator projektu")
        p = rows[key]
        for field in ("version", "page", "updated", "summary", "name"):
            check(generated[key][field] == p[field], f"Niespójny katalog dla {key}")
        ver = version(p["version"])
        day = date(p["updated"])
        page = ("skin-" if key == "aiohd-next" else "plugin-") + key
        check(p["page"] == page + ".html", f"Nieprawidłowa karta {key}")
        links[key] = SITE + page
        names[key] = plain("PiconUpdater" if key == "picon-updater" else p["name"])
        packages = [f for f in catalog["files"] if f["project_id"] == key
                    and f["kind"] in ("IPK", "DEB") and f["status"] == "Aktualna"]
        expected = {"IPK"} if key == "aiohd-next" else {"IPK", "DEB"}
        check(len(packages) == len(expected) and {f["kind"] for f in packages} == expected,
              f"Brak kompletu pakietów {key}")
        for item in packages:
            check(item["version"] == ver and date(item["date"]) == day and item["sourcePage"] == p["page"]
                  and re.fullmatch(r"[a-f0-9]{64}", item["sha256"]), f"Niespójne wydanie {key}")
            check(item["access"] == ("vip_only" if key == "aio-tvp-live" else "publiczny"),
                  f"Zmieniono zasady dostępu {key}")
        if key == "aio-tvp-live":
            continue
        repo = sources[key]
        check(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", repo), "Nieprawidłowa nazwa repozytorium")
        brief = briefs.get(key, {})
        # Keep the author's short copy only while both the version and the site text match.
        digest = hashlib.sha256(p["summary"].encode()).hexdigest()[:16]
        unchanged = (brief.get("version"), brief.get("digest")) == (ver, digest)
        description = brief["summary"] if unchanged else p["summary"]
        row = (f"| [{names[key]}](https://github.com/OliOli2013/{repo}) | [{ver}]({links[key]}) | "
               f"{p['updated']} | {plain(description)} |")
        table.append((-day.toordinal(), ORDER.index(key) if key in ORDER else len(ORDER), row))

    output = ["| Projekt i kod | Wersja i pobieranie | Data wydania | Zastosowanie |",
              "| --- | --- | --- | --- |", *(row for _, _, row in sorted(table))]
    tests = [f for f in catalog["files"] if f["project_id"] == "aiohd-next" and f["kind"] == "IPK"
             and f["status"] == "Testowa" and f["version"] != rows["aiohd-next"]["version"]]
    if tests:
        beta = max(tests, key=lambda x: date(x["date"]))
        ver = version(beta["version"])
        where = links["aiohd-next"]
        if ver == "5.1.0-r0":
            where += "#meridian-pulse-51"
            ver = "Meridian Pulse " + ver
        output.extend(["", f"**AIOHD NEXT** ma również [wersję testową {ver}]({where}) z {beta['date']}."])
    napisy = rows["aio-napisy-pl"]["version"]
    note = f"**AIO Napisy PL** z silnikiem AIO Local pobierzesz z [karty wersji {napisy}]({links['aio-napisy-pl']})."
    if (rows["aio-panel"]["version"], napisy) == ("18.3.0", "2.0.0"):
        note += " Instalator w AIO Panelu 18.3.0 nadal oferuje wersję 1.0.0."
    output.extend(["", note])
    text = section(original, "releases", "\n".join(output))

    images = []
    for key in GALLERY:
        path = previews[rows[key]["page"]][0]
        check(re.fullmatch(r"assets/img/[A-Za-z0-9_./+-]+\.(?:webp|png|jpe?g)", path)
              and all(p not in ("", ".", "..") for p in path.split("/")), f"Nieprawidłowy obraz {key}")
        image_url = f"https://raw.githubusercontent.com/{UPSTREAM}/main/{path}"
        images.append(f"[![{names[key]} na tunerze]({image_url})]({links[key]})")
    gallery = ("| " + " | ".join(names[k] for k in GALLERY) + " |\n| :---: | :---: | :---: |\n| "
               + " | ".join(images) + " |")
    text = section(text, "gallery", gallery)
    tvp = rows["aio-tvp-live"]
    return section(text, "tvp", (
        "W każdym wariancie pierwszy bukiet IPTV to **AIO-IPTV TVP**. Zawiera 42 pozycje, "
        "w tym 16 regionów TVP3. Do odbioru potrzebujesz "
        f"[AIO TVP Live {tvp['version']}]({links['aio-tvp-live']}) z {tvp['updated']}. "
        "Pobieranie tej wtyczki jest dostępne tylko dla VIP. Przed wymianą listy wykonaj kopię swoich bukietów."
    ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site-dir", type=Path, help="Local checkout of aio-iptv-projekt for offline testing")
    parser.add_argument("--check", action="store_true", help="Fail rather than writing if the profile is stale")
    args = parser.parse_args()
    path = ROOT / "README.md"
    check(not path.is_symlink(), "README musi być plikiem")
    source = path.read_bytes().decode("utf-8")
    updated = render(source, snapshot(args.site_dir))
    if source != updated:
        if args.check:
            raise SystemExit("Profil GitHub wymaga synchronizacji.")
        path.write_bytes(updated.encode("utf-8"))
        print("Zaktualizowano README.md.")


if __name__ == "__main__":
    main()
