import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rewind import config, media

PHOTO = {"thumbnails": [{"url": "https://a.co/small"}, {"url": "https://a.co/big"}]}
VIDEO = {"formats": [{"ext": "mp4"}], "duration": 5}


class Carousels(unittest.TestCase):
    def look(self, info, missing=()):
        def download(*args, **_):
            template = args[args.index("-o") + 1].replace("%(ext)s", "mp4")
            for n, slide in enumerate(media.slides_of(info), 1):
                if slide.get("formats") and n not in missing:
                    index = {"playlist_index": n} if info.get("_type") == "playlist" else {}
                    Path(template % index).write_text("v")
        with mock.patch.multiple(media, check_public=mock.DEFAULT, lookup=mock.Mock(return_value=info), yt_dlp=download,
                                 fetch_image=lambda s, t: t.write_text("p"), transcribe=lambda p: "speech " + p.stem,
                                 screen_text=lambda p, d, f: "frames " + p.stem,
                                 read_images=lambda f: "words " + f[0].stem):
            return media.look_at("https://www.instagram.com/p/X/")

    def test_mixed_slides(self):
        out = self.look({"_type": "playlist", "title": "Post", "description": "cap", "entries": [PHOTO, VIDEO, PHOTO]})
        self.assertEqual(out["screen_text"], "Slide 1: words 001-photo\nSlide 2: frames 002\nSlide 3: words 003-photo")
        self.assertEqual((out["transcript"], out["caption"], out["problem"]), ("Slide 2: speech 002", "cap", ""))

    def test_single_photo_and_single_video(self):
        self.assertEqual(self.look({"title": "a", **PHOTO})["screen_text"], "words 001-photo")
        out = self.look({"title": "a", **VIDEO})
        self.assertEqual((out["transcript"], out["screen_text"], out["duration"]), ("speech 001", "frames 001", 5))

    def test_one_bad_slide_keeps_the_rest(self):
        out = self.look({"_type": "playlist", "title": "Post", "entries": [VIDEO, PHOTO]}, missing=[1])
        self.assertIn("Slide 1", out["problem"])
        self.assertIn("Slide 2: words", out["screen_text"])

    def test_silent_video(self):
        with tempfile.TemporaryDirectory() as folder:
            clip = folder + "/silent.mp4"
            subprocess.run([config.tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "color=red:s=64x64:d=1", clip], check=True)
            self.assertEqual(media.transcribe(clip), "")

    def test_tiktok_photo_post(self):
        error = media.MediaError("ERROR: Unsupported URL: https://www.tiktok.com/@some.one/photo/744957?x=1")
        with mock.patch.multiple(media, check_public=mock.DEFAULT, lookup=mock.Mock(side_effect=error)):
            out = media.look_at("https://vm.tiktok.com/ZM123/")
        self.assertEqual(out["creator"], "some.one")
        self.assertIn("screenshots", out["problem"])


if __name__ == "__main__":
    unittest.main()
