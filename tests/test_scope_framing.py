"""Regression coverage for scope pictures embedded in delivery canvases."""
from fractions import Fraction
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import mp4_to_dcp
from slide_support import append_slide


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg required')
class ScopeFramingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.ffmpeg = shutil.which('ffmpeg')
        self.ffprobe = shutil.which('ffprobe')

    def source(self, name, video_filter, sar='1/1'):
        path = self.root / f'{name}.mkv'
        subprocess.run([
            self.ffmpeg, '-v', 'error', '-f', 'lavfi', '-i',
            f'{video_filter},setsar={sar}', '-f', 'lavfi', '-i',
            'anullsrc=r=48000:cl=5.1', '-t', '2', '-c:v', 'ffv1',
            '-c:a', 'pcm_s24le', str(path),
        ], check=True)
        return path

    def probe(self, path):
        result = subprocess.run([
            self.ffprobe, '-v', 'error', '-show_streams', '-of', 'json', str(path),
        ], check=True, capture_output=True, text=True)
        return json.loads(result.stdout)['streams']

    def test_letterboxed_scope_becomes_native_scope_and_slide_fits_new_canvas(self):
        source = self.source('boxed', 'color=white:s=320x134:r=24,pad=320:180:0:22:black')
        crop = mp4_to_dcp.detect_scope_crop(self.ffmpeg, self.ffprobe, source)
        self.assertEqual(crop, (320, 134, 0, 22))
        before_audio = subprocess.check_output([
            self.ffmpeg, '-v', 'error', '-i', str(source), '-map', '0:a:0', '-f', 's24le', '-',
        ])
        mp4_to_dcp.crop_scope_master(self.ffmpeg, source, crop)
        video, audio = self.probe(source)
        self.assertEqual((video['width'], video['height']), (320, 134))
        self.assertEqual(audio['channels'], 6)
        after_audio = subprocess.check_output([
            self.ffmpeg, '-v', 'error', '-i', str(source), '-map', '0:a:0', '-f', 's24le', '-',
        ])
        self.assertEqual(before_audio, after_audio)
        slide = self.root / 'slide.ppm'
        slide.write_bytes(b'P6\n64 64\n255\n' + bytes([255, 255, 255]) * 64 * 64)
        self.assertTrue(append_slide(self.ffmpeg, self.ffprobe, source, slide, 0.5))
        video = self.probe(source)[0]
        self.assertEqual((video['width'], video['height']), (320, 134))
        frame = subprocess.check_output([
            self.ffmpeg, '-v', 'error', '-ss', '2.2', '-i', str(source),
            '-frames:v', '1', '-pix_fmt', 'gray', '-f', 'rawvideo', '-',
        ])
        # A square slide is fully fitted to the scope height, with side padding.
        self.assertGreater(frame[67 * 320 + 160], 240)
        self.assertLess(frame[67 * 320], 5)

    def test_native_scope_flat_and_black_sources_are_not_cropped(self):
        for name, video_filter, sar in (
            ('scope', 'color=white:s=320x134:r=24', '1/1'),
            ('flat', 'color=white:s=320x180:r=24', '1/1'),
            ('black', 'color=black:s=320x180:r=24', '1/1'),
            ('anamorphic', 'color=white:s=320x180:r=24', '4/3'),
        ):
            with self.subTest(name=name):
                source = self.source(name, video_filter, sar)
                self.assertIsNone(mp4_to_dcp.detect_scope_crop(self.ffmpeg, self.ffprobe, source))

    def test_anamorphic_letterbox_uses_display_aspect_ratio(self):
        source = self.source('anamorphic-boxed',
                             'color=white:s=320x180:r=24,pad=320:240:0:30:black', '4/3')
        crop = mp4_to_dcp.detect_scope_crop(self.ffmpeg, self.ffprobe, source)
        self.assertEqual(crop, (320, 180, 0, 30))
        mp4_to_dcp.crop_scope_master(self.ffmpeg, source, crop)
        video = self.probe(source)[0]
        sar = Fraction(video['sample_aspect_ratio'].replace(':', '/'))
        self.assertEqual(sar, Fraction(4, 3))
        self.assertAlmostEqual(video['width'] * float(sar) / video['height'], 2.37037, places=4)

    def test_wider_picture_in_one_sample_prevents_letterbox_crop(self):
        source = self.source('variable',
            "color=white:s=320x180:r=24,drawbox=x=0:y=0:w=iw:h=22:color=black:t=fill:enable='lt(t,1)',"
            "drawbox=x=0:y=156:w=iw:h=24:color=black:t=fill:enable='lt(t,1)'")
        self.assertIsNone(mp4_to_dcp.detect_scope_crop(self.ffmpeg, self.ffprobe, source))


if __name__ == '__main__':
    unittest.main()
