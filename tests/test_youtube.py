import unittest

from shortownia.core import AppError
from shortownia.youtube import is_youtube, video_url


class YoutubeTests(unittest.TestCase):
    def test_normalizes_single_videos_and_ignores_playlist_parameters(self):
        for url in ("https://youtu.be/BaW_jenozKc?t=20",
                    "https://www.youtube.com/watch?v=BaW_jenozKc&list=PL123",
                    "https://m.youtube.com/shorts/BaW_jenozKc",
                    "https://youtube.com/live/BaW_jenozKc"):
            with self.subTest(url=url):
                self.assertEqual(video_url(url), "https://www.youtube.com/watch?v=BaW_jenozKc")

    def test_requires_a_video_and_recognizes_only_youtube_hosts(self):
        self.assertFalse(is_youtube("https://youtube.com.example.com/watch?v=BaW_jenozKc"))
        for url in ("https://youtube.com/playlist?list=PL123", "https://youtube.com/@channel",
                    "https://example.com/watch?v=BaW_jenozKc", "https://youtube.com/watch?v=bad"):
            with self.subTest(url=url), self.assertRaises(AppError):
                video_url(url)


if __name__ == "__main__":
    unittest.main()
