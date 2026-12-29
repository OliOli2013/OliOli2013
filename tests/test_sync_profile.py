import json
import unittest
from unittest.mock import patch

from scripts import sync_profile as sync


class ProfileSyncTest(unittest.TestCase):
    def setUp(self):
        self.original = (sync.ROOT / 'README.md').read_text() + "\nTreść autora\n"
        self.sources = {key: key + '-Plugin' for key in sync.ORDER}
        self.projects, self.files, self.covers = {}, [], {}
        for key in [*sync.ORDER, "aio-tvp-live"]:
            page = ("skin-" if key == "aiohd-next" else "plugin-") + key + ".html"
            self.projects[key] = dict(id=key, page=page, name=key.title(), version="10.0.0",
                                      updated="01.01.2027", summary="Opis projektu " + key)
            for kind in (["IPK"] if key == "aiohd-next" else ["IPK", "DEB"]):
                self.files.append(dict(project_id=key, kind=kind, status="Aktualna", version="10.0.0",
                                       date="01.01.2027", sourcePage=page, sha256="d" * 64,
                                       access="vip_only" if key == "aio-tvp-live" else "publiczny"))
            if key in sync.GALLERY:
                self.covers[page] = [f"assets/img/releases/{key}-10.0.0.webp", key]
        self.files.append(dict(project_id="aiohd-next", kind="IPK", status="Testowa",
                               version="11.0.0-r0", date="03.01.2027"))

    def read(self, path):
        if path == sync.FILES[-1]:
            return ("const previews=Object.freeze(" + json.dumps(self.covers) + ");").encode()
        projects = list(self.projects.values())
        documents = [projects, dict(projects=projects, files=self.files), self.sources]
        return json.dumps(documents[sync.FILES.index(path)]).encode()

    def render(self, original=None):
        return sync.render(original or self.original, self.read)

    def test_release_and_gallery(self):
        before = self.render()
        key = "simple-iptv-epg"
        self.projects[key].update(version="11.9.9-r2", updated="02.01.2027", summary="Poprawiony import EPG.")
        for item in self.files:
            if item["project_id"] == key:
                item.update(version="11.9.9-r2", date="02.01.2027")
        result = self.render(before)
        self.assertIn("simple-iptv-epg-10.0.0.webp", result)  # No fabricated preview.
        self.covers["plugin-simple-iptv-epg.html"][0] = "assets/img/releases/new.png"
        result = self.render(result)
        self.assertIn("new.png", result)
        self.assertNotIn("simple-iptv-epg-10.0.0.webp", result)
        self.assertEqual(self.render(result), result)
        self.assertTrue(result.endswith("\nTreść autora\n"))
        rows = [line for line in result.splitlines() if line.startswith("| [") and "github.com/" in line]
        self.assertEqual(len(rows), 11)
        self.assertIn("11.9.9-r2", rows[0])
        self.assertIn("02.01.2027 | Poprawiony import EPG.", rows[0])
        self.assertIn("wersję testową 11.0.0-r0", result)
        self.assertNotIn("meridian-pulse-51", result)
        self.assertNotIn("Instalator w AIO Panelu", result)
        self.assertIn("AIO TVP Live 10.0.0", result)
        self.assertIn("tylko dla VIP", result)

    def test_bad_metadata_or_incomplete_upload(self):
        for field, value in (("version", "11.1"), ("date", "31.02.2027"), ("sha256", "?"),
                             ("access", "vip_only"), ("kind", "ZIP"), ("status", "Archiwum")):
            with self.subTest(field=field), patch.dict(self.files[0], {field: value}), self.assertRaises(ValueError):
                self.render()
        self.files[-2]["access"] = "publiczny"
        with self.assertRaises(ValueError):
            self.render()

    def test_invalid_section_or_paths(self):
        with self.assertRaises(ValueError):
            self.render(self.original.replace("<!-- aio:tvp:end -->", ""))
        with patch.dict(self.sources, {"aio-panel": "x)[link](evil)"}), self.assertRaises(ValueError):
            self.render()
        with patch.dict(self.projects["aio-panel"], page="unknown.html"), self.assertRaises(ValueError):
            self.render()
        self.covers["plugin-iptv-dream.html"][0] = "assets/img/../../token.jpg"
        with self.assertRaises(ValueError):
            self.render()

    def test_untrusted_text(self):
        self.projects["aio-panel"]["summary"] = "Opis | <img>\n[klik](https://evil.example/x) @name"
        result = self.render()
        self.assertNotIn("evil.example", result)
        self.assertIn(r"Opis \| &lt;img&gt; \[klik\]\( \@name", result)

    def test_single_revision(self):
        sha = "a" * 40
        with patch.object(sync, "github", side_effect=[{"sha": sha}, b"1", b"2"]) as fetch:
            read = sync.snapshot()
            read("one")
            read("two")
        self.assertEqual([c.args[0] for c in fetch.call_args_list],
                         ["commits/main", f"contents/one?ref={sha}", f"contents/two?ref={sha}"])


if __name__ == "__main__":
    unittest.main()
